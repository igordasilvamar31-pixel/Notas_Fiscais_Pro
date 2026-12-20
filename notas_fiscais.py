import base64
from datetime import date, datetime, timedelta
import gspread
from google.oauth2.service_account import Credentials
import pandas as pd
import requests
import streamlit as st

st.set_page_config(page_title="Controle de Notas Fiscais", layout="wide")

ID_PLANILHA = "1QNRVz8m7SnhUigFVGUsVz20LaodAUudpdxnEifCAJYU"

COLUNAS_NOTAS = [
    "ID",
    "Número NF",
    "Data Emissão",
    "Data Vencimento",
    "Status Pagamento",
    "Data Pagamento",
    "Cliente",
    "CPF/CNPJ",
    "Serviço",
    "Pedido de Compra",
    "Valor Bruto (R$)",
    "Valor Líquido (R$)",
    "Lançado Por",
    "Link PDF",
]

COLUNAS_CLIENTES = [
    "ID Cliente",
    "Tipo",
    "Nome Cliente",
    "CPF/CNPJ",
    "Contato / Observação",
]

NOMES_MESES = {
    1: "01 - Janeiro",
    2: "02 - Fevereiro",
    3: "03 - Março",
    4: "04 - Abril",
    5: "05 - Maio",
    6: "06 - Junho",
    7: "07 - Julho",
    8: "08 - Agosto",
    9: "09 - Setembro",
    10: "10 - Outubro",
    11: "11 - Novembro",
    12: "12 - Dezembro",
}


# ==========================================
# CONTROLE DE ACESSO (MÚLTIPLOS USUÁRIOS)
# ==========================================
def verificar_login():
    if "usuario_logado" not in st.session_state:
        st.session_state["usuario_logado"] = None

    if st.session_state["usuario_logado"]:
        return True

    st.title("Acesso Restrito - Controle de Notas Fiscais")

    if "usuarios" not in st.secrets:
        st.error(
            "Usuários não configurados nos Secrets. Adicione a seção '[usuarios]' nos Secrets do Streamlit."
        )
        st.stop()

    usuarios_cadastrados = dict(st.secrets["usuarios"])
    lista_nomes = list(usuarios_cadastrados.keys())

    with st.form("form_login"):
        usuario_selecionado = st.selectbox("Selecione o Funcionário:", lista_nomes)
        senha_digitada = st.text_input("Senha:", type="password")
        btn_entrar = st.form_submit_button("Entrar", type="primary")

        if btn_entrar:
            senha_correta = str(usuarios_cadastrados.get(usuario_selecionado, ""))
            if senha_digitada == senha_correta and senha_digitada != "":
                st.session_state["usuario_logado"] = usuario_selecionado
                st.rerun()
            else:
                st.error("Senha incorreta para este funcionário.")

    return False


if not verificar_login():
    st.stop()


# ==========================================
# CONEXÃO COM GOOGLE SHEETS E APPS SCRIPT
# ==========================================
@st.cache_resource
def conectar_planilha():
    escopos = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive",
    ]
    credenciais_dict = dict(st.secrets["gcp_service_account"])
    creds = Credentials.from_service_account_info(credenciais_dict, scopes=escopos)
    cliente = gspread.authorize(creds)
    planilha = cliente.open_by_key(ID_PLANILHA)

    # 1. Aba principal de Notas Fiscais (migra colunas antigas automaticamente)
    aba_notas = planilha.sheet1
    primeira_linha_notas = aba_notas.row_values(1)
    if not primeira_linha_notas:
        aba_notas.update(values=[COLUNAS_NOTAS], range_name="A1")
    elif primeira_linha_notas != COLUNAS_NOTAS:
        valores_antigos = aba_notas.get_all_values()
        if len(valores_antigos) > 1:
            df_antigo = pd.DataFrame(valores_antigos[1:], columns=valores_antigos[0])
            if "CNPJ" in df_antigo.columns and "CPF/CNPJ" not in df_antigo.columns:
                df_antigo["CPF/CNPJ"] = df_antigo["CNPJ"]
            if "Status Pagamento" not in df_antigo.columns:
                df_antigo["Status Pagamento"] = "Em aberto"
            else:
                df_antigo["Status Pagamento"] = df_antigo["Status Pagamento"].replace(
                    "", "Em aberto"
                )
            if "Data Pagamento" not in df_antigo.columns:
                df_antigo["Data Pagamento"] = ""
            # Preenche Valor Bruto com Valor Líquido nos registros antigos caso não existisse
            if "Valor Bruto (R$)" not in df_antigo.columns:
                df_antigo["Valor Bruto (R$)"] = df_antigo.get("Valor Líquido (R$)", "0.00")
            else:
                df_antigo["Valor Bruto (R$)"] = df_antigo["Valor Bruto (R$)"].mask(
                    df_antigo["Valor Bruto (R$)"] == "",
                    df_antigo.get("Valor Líquido (R$)", "0.00"),
                )
            for col in COLUNAS_NOTAS:
                if col not in df_antigo.columns:
                    df_antigo[col] = ""
            df_migrado = df_antigo[COLUNAS_NOTAS]
            aba_notas.clear()
            aba_notas.update(
                values=[COLUNAS_NOTAS] + df_migrado.values.tolist(),
                range_name="A1",
                value_input_option="USER_ENTERED",
            )
        else:
            aba_notas.update(values=[COLUNAS_NOTAS], range_name="A1")

    # 2. Aba de Cadastro de Clientes
    try:
        aba_clientes = planilha.worksheet("Clientes")
    except gspread.exceptions.WorksheetNotFound:
        aba_clientes = planilha.add_worksheet(title="Clientes", rows=500, cols=10)
        aba_clientes.update(values=[COLUNAS_CLIENTES], range_name="A1")

    primeira_linha_cli = aba_clientes.row_values(1)
    if not primeira_linha_cli:
        aba_clientes.update(values=[COLUNAS_CLIENTES], range_name="A1")
    elif primeira_linha_cli != COLUNAS_CLIENTES:
        valores_cli_antigos = aba_clientes.get_all_values()
        if len(valores_cli_antigos) > 1:
            df_cli_antigo = pd.DataFrame(
                valores_cli_antigos[1:], columns=valores_cli_antigos[0]
            )
            if "CNPJ" in df_cli_antigo.columns and "CPF/CNPJ" not in df_cli_antigo.columns:
                df_cli_antigo["CPF/CNPJ"] = df_cli_antigo["CNPJ"]
            if "Tipo" not in df_cli_antigo.columns:
                df_cli_antigo["Tipo"] = df_cli_antigo["CPF/CNPJ"].apply(
                    lambda x: "Pessoa Física"
                    if len("".join(filter(str.isdigit, str(x)))) == 11
                    else "Pessoa Jurídica"
                )
            for col in COLUNAS_CLIENTES:
                if col not in df_cli_antigo.columns:
                    df_cli_antigo[col] = ""
            df_cli_migrado = df_cli_antigo[COLUNAS_CLIENTES]
            aba_clientes.clear()
            aba_clientes.update(
                values=[COLUNAS_CLIENTES] + df_cli_migrado.values.tolist(),
                range_name="A1",
                value_input_option="USER_ENTERED",
            )
        else:
            aba_clientes.update(values=[COLUNAS_CLIENTES], range_name="A1")

    return aba_notas, aba_clientes


def carregar_notas():
    aba_notas, _ = conectar_planilha()
    valores = aba_notas.get_all_values()
    if len(valores) <= 1:
        return pd.DataFrame(columns=COLUNAS_NOTAS)

    cabecalho = valores[0]
    linhas = valores[1:]
    df = pd.DataFrame(linhas, columns=cabecalho).astype(str)

    for col in COLUNAS_NOTAS:
        if col not in df.columns:
            df[col] = ""
    df["Status Pagamento"] = df["Status Pagamento"].replace("", "Em aberto")
    df["Valor Bruto (R$)"] = df["Valor Bruto (R$)"].mask(
        df["Valor Bruto (R$)"] == "", df["Valor Líquido (R$)"]
    )
    return df[COLUNAS_NOTAS]


def salvar_notas_completas(df):
    aba_notas, _ = conectar_planilha()
    aba_notas.clear()
    dados_lista = [COLUNAS_NOTAS] + df[COLUNAS_NOTAS].values.tolist()
    aba_notas.update(
        values=dados_lista, range_name="A1", value_input_option="USER_ENTERED"
    )


def carregar_clientes():
    _, aba_clientes = conectar_planilha()
    valores = aba_clientes.get_all_values()
    if len(valores) <= 1:
        return pd.DataFrame(columns=COLUNAS_CLIENTES)

    cabecalho = valores[0]
    linhas = valores[1:]
    df = pd.DataFrame(linhas, columns=cabecalho).astype(str)

    for col in COLUNAS_CLIENTES:
        if col not in df.columns:
            df[col] = ""
    return df[COLUNAS_CLIENTES]


def salvar_clientes_completos(df):
    _, aba_clientes = conectar_planilha()
    aba_clientes.clear()
    dados_lista = [COLUNAS_CLIENTES] + df[COLUNAS_CLIENTES].values.tolist()
    aba_clientes.update(
        values=dados_lista, range_name="A1", value_input_option="USER_ENTERED"
    )


def enviar_pdf_apps_script(arquivo_uploaded, numero_nf):
    if arquivo_uploaded is None:
        return ""

    if "apps_script_url" not in st.secrets:
        raise ValueError(
            "URL do Apps Script não configurada nos Secrets (apps_script_url)."
        )

    url_script = st.secrets["apps_script_url"]
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    nf_limpa = str(numero_nf).replace("/", "-").replace(" ", "_")
    nome_limpo = arquivo_uploaded.name.replace(" ", "_")
    nome_final = f"NF_{nf_limpa}_{timestamp}_{nome_limpo}"

    conteudo_b64 = base64.b64encode(arquivo_uploaded.getvalue()).decode("utf-8")
    payload = {
        "nome_arquivo": nome_final,
        "mime_type": "application/pdf",
        "dados_base64": conteudo_b64,
    }

    resposta = requests.post(url_script, json=payload, timeout=60)
    resposta.raise_for_status()
    resultado = resposta.json()

    if resultado.get("status") == "ok":
        return resultado.get("link", "")
    else:
        raise RuntimeError(
            f"Erro no Google Apps Script: {resultado.get('mensagem', 'Erro desconhecido')}"
        )


def calcular_situacao_visual(row):
    status_base = str(row.get("Status Pagamento", "Em aberto")).strip()
    if status_base == "Pago":
        return "✅ Pago"
    if status_base == "Cancelado":
        return "❌ Cancelado"

    venc_str = str(row.get("Data Vencimento", "")).strip()
    try:
        data_venc = datetime.strptime(venc_str, "%d/%m/%Y").date()
        hoje = date.today()
        if data_venc < hoje:
            dias_atraso = (hoje - data_venc).days
            return f"🔴 Vencido ({dias_atraso}d)"
        elif data_venc == hoje:
            return "🟡 Vence Hoje"
        else:
            return "🟡 Em aberto"
    except ValueError:
        return "🟡 Em aberto"


def preparar_dataframe_com_competencia(df):
    """Adiciona colunas auxiliares de Ano, Mês, Situação, Valor Bruto e Valor Líquido."""
    df_proc = df.copy()
    df_proc["Data_Emissao_dt"] = pd.to_datetime(
        df_proc["Data Emissão"], format="%d/%m/%Y", errors="coerce"
    )
    df_proc["Ano"] = df_proc["Data_Emissao_dt"].dt.year.fillna(0).astype(int)
    df_proc["Mes_Num"] = df_proc["Data_Emissao_dt"].dt.month.fillna(0).astype(int)
    df_proc["Mês"] = df_proc["Mes_Num"].map(NOMES_MESES).fillna("Sem Data")
    df_proc["Situação"] = df_proc.apply(calcular_situacao_visual, axis=1)
    df_proc["Valor Líquido Num"] = (
        df_proc["Valor Líquido (R$)"]
        .replace("", "0")
        .str.replace(",", ".")
        .astype(float)
    )
    df_proc["Valor Bruto Num"] = (
        df_proc["Valor Bruto (R$)"]
        .replace("", "0")
        .str.replace(",", ".")
        .astype(float)
    )
    return df_proc


# ==========================================
# CABEÇALHO DO SISTEMA
# ==========================================
col_titulo, col_user, col_sair = st.columns([5, 2, 1])
with col_titulo:
    st.title("Controle de Notas Fiscais Emitidas")
with col_user:
    st.markdown(f"**Usuário:** {st.session_state['usuario_logado']}")
with col_sair:
    if st.button("Sair"):
        st.session_state["usuario_logado"] = None
        st.rerun()

aba_clientes, aba_cadastro, aba_consulta, aba_impostos, aba_edicao = st.tabs([
    "1. Cadastro de Clientes",
    "2. Cadastrar Nova Nota",
    "3. Notas por Mês/Ano e Status",
    "4. Cálculo de Impostos",
    "5. Editar ou Excluir",
])

# ==========================================
# ABA 1: CADASTRO, EDIÇÃO E EXCLUSÃO DE CLIENTES
# ==========================================
with aba_clientes:
    st.subheader("Cadastrar Novo Cliente")
    df_clientes = carregar_clientes()

    tipo_pessoa = st.radio(
        "Tipo de Cliente:",
        options=["Pessoa Jurídica (CNPJ)", "Pessoa Física (CPF)"],
        horizontal=True,
        key="rad_novo_cli",
    )

    eh_pf = tipo_pessoa == "Pessoa Física (CPF)"
    label_nome = "Nome Completo *" if eh_pf else "Razão Social *"
    placeholder_nome = "Ex: João da Silva" if eh_pf else "Ex: Empresa Exemplo Ltda"
    label_doc = "CPF *" if eh_pf else "CNPJ *"
    placeholder_doc = "000.000.000-00" if eh_pf else "00.000.000/0001-00"
    tipo_salvar = "Pessoa Física" if eh_pf else "Pessoa Jurídica"

    with st.form("form_cadastro_cliente", clear_on_submit=True):
        col_c1, col_c2 = st.columns(2)
        with col_c1:
            novo_nome_cliente = st.text_input(
                label_nome,
                placeholder=placeholder_nome,
            )
            novo_contato_cliente = st.text_input(
                "Contato / E-mail / Observação (Opcional)",
                placeholder="Ex: cliente@email.com.br ou (92) 99999-9999",
            )
        with col_c2:
            novo_doc_cliente = st.text_input(
                label_doc, placeholder=placeholder_doc
            )

        btn_salvar_cliente = st.form_submit_button(
            "Salvar Cliente", type="primary"
        )

        if btn_salvar_cliente:
            nome_limpo = novo_nome_cliente.strip()
            doc_limpo = novo_doc_cliente.strip()
            doc_numeros = "".join(filter(str.isdigit, doc_limpo))

            if not nome_limpo or not doc_limpo:
                st.error(
                    f"Preencha o {label_nome.replace(' *', '')} e o {label_doc.replace(' *', '')}."
                )
            elif eh_pf and len(doc_numeros) != 11:
                st.error("O CPF deve conter exatamente 11 dígitos.")
            elif not eh_pf and len(doc_numeros) != 14:
                st.error("O CNPJ deve conter exatamente 14 dígitos.")
            else:
                nomes_existentes = (
                    df_clientes["Nome Cliente"].str.strip().str.lower().tolist()
                )
                docs_existentes = (
                    df_clientes["CPF/CNPJ"]
                    .str.replace(r"\D", "", regex=True)
                    .tolist()
                )

                if nome_limpo.lower() in nomes_existentes:
                    st.warning(
                        f"O cliente '{nome_limpo}' já está cadastrado na base."
                    )
                elif doc_numeros in docs_existentes:
                    st.warning(
                        f"Já existe um cliente cadastrado com o documento '{doc_limpo}'."
                    )
                else:
                    try:
                        _, aba_cli_sheet = conectar_planilha()
                        id_cli = datetime.now().strftime("%Y%m%d%H%M%S%f")[:14]
                        nova_linha_cli = [
                            id_cli,
                            tipo_salvar,
                            nome_limpo,
                            doc_limpo,
                            novo_contato_cliente.strip(),
                        ]
                        aba_cli_sheet.append_row(
                            nova_linha_cli, value_input_option="USER_ENTERED"
                        )
                        st.success(
                            f"Cliente '{nome_limpo}' ({tipo_salvar}) cadastrado com sucesso!"
                        )
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao cadastrar cliente: {e}")

    st.divider()
    st.subheader("Clientes Cadastrados")

    if df_clientes.empty:
        st.info(
            "Nenhum cliente cadastrado ainda. Cadastre o primeiro cliente acima para liberar o lançamento de notas."
        )
    else:
        busca_cli = st.text_input("Buscar cliente por nome ou CPF/CNPJ:")
        if busca_cli:
            mask_cli = df_clientes.apply(
                lambda r: busca_cli.lower() in str(r).lower(), axis=1
            )
            df_cli_exibir = df_clientes[mask_cli]
        else:
            df_cli_exibir = df_clientes

        st.dataframe(
            df_cli_exibir[["Tipo", "Nome Cliente", "CPF/CNPJ", "Contato / Observação"]],
            use_container_width=True,
            hide_index=True,
        )

        # --- EDITAR CLIENTE CADASTRADO ---
        with st.expander("Editar Dados de um Cliente Cadastrado", expanded=False):
            opcoes_cli_edit = {
                f"{r['Nome Cliente']} ({r['CPF/CNPJ']})": r["ID Cliente"]
                for _, r in df_clientes.sort_values(by="Nome Cliente").iterrows()
            }
            cli_edit_sel = st.selectbox(
                "Selecione o cliente para editar:",
                list(opcoes_cli_edit.keys()),
                key="sel_cli_editar",
            )
            id_cli_edit = opcoes_cli_edit[cli_edit_sel]
            idx_cli = df_clientes[df_clientes["ID Cliente"] == id_cli_edit].index[0]
            reg_cli = df_clientes.loc[idx_cli]

            idx_tipo_atual = 1 if reg_cli["Tipo"] == "Pessoa Física" else 0
            edit_tipo_radio = st.radio(
                "Tipo de Pessoa:",
                options=["Pessoa Jurídica (CNPJ)", "Pessoa Física (CPF)"],
                index=idx_tipo_atual,
                horizontal=True,
                key=f"rad_edit_cli_{id_cli_edit}",
            )
            edit_eh_pf = edit_tipo_radio == "Pessoa Física (CPF)"
            edit_label_nome = "Nome Completo *" if edit_eh_pf else "Razão Social *"
            edit_label_doc = "CPF *" if edit_eh_pf else "CNPJ *"
            edit_tipo_final = "Pessoa Física" if edit_eh_pf else "Pessoa Jurídica"

            with st.form(f"form_editar_cliente_{id_cli_edit}"):
                ec1, ec2 = st.columns(2)
                with ec1:
                    edit_cli_nome = st.text_input(
                        edit_label_nome, value=reg_cli["Nome Cliente"]
                    )
                    edit_cli_contato = st.text_input(
                        "Contato / E-mail / Observação",
                        value=reg_cli["Contato / Observação"],
                    )
                with ec2:
                    edit_cli_doc = st.text_input(
                        edit_label_doc, value=reg_cli["CPF/CNPJ"]
                    )

                atualizar_notas_cli = st.checkbox(
                    "Atualizar também o Nome e CPF/CNPJ nas notas fiscais já emitidas para este cliente",
                    value=True,
                )

                btn_salvar_edit_cli = st.form_submit_button(
                    "Salvar Alterações do Cliente", type="primary"
                )

                if btn_salvar_edit_cli:
                    nome_novo_limpo = edit_cli_nome.strip()
                    doc_novo_limpo = edit_cli_doc.strip()
                    doc_novo_nums = "".join(filter(str.isdigit, doc_novo_limpo))

                    if not nome_novo_limpo or not doc_novo_limpo:
                        st.error("Preencha o Nome/Razão Social e o CPF/CNPJ.")
                    elif edit_eh_pf and len(doc_novo_nums) != 11:
                        st.error("O CPF deve conter exatamente 11 dígitos.")
                    elif not edit_eh_pf and len(doc_novo_nums) != 14:
                        st.error("O CNPJ deve conter exatamente 14 dígitos.")
                    else:
                        outros_clientes = df_clientes[
                            df_clientes["ID Cliente"] != id_cli_edit
                        ]
                        nomes_outros = (
                            outros_clientes["Nome Cliente"]
                            .str.strip()
                            .str.lower()
                            .tolist()
                        )
                        docs_outros = (
                            outros_clientes["CPF/CNPJ"]
                            .str.replace(r"\D", "", regex=True)
                            .tolist()
                        )

                        if nome_novo_limpo.lower() in nomes_outros:
                            st.warning(
                                f"Já existe outro cliente com o nome '{nome_novo_limpo}'."
                            )
                        elif doc_novo_nums in docs_outros:
                            st.warning(
                                f"Já existe outro cliente com o documento '{doc_novo_limpo}'."
                            )
                        else:
                            try:
                                nome_antigo = reg_cli["Nome Cliente"]
                                df_clientes.loc[idx_cli, "Tipo"] = edit_tipo_final
                                df_clientes.loc[idx_cli, "Nome Cliente"] = (
                                    nome_novo_limpo
                                )
                                df_clientes.loc[idx_cli, "CPF/CNPJ"] = doc_novo_limpo
                                df_clientes.loc[idx_cli, "Contato / Observação"] = (
                                    edit_cli_contato.strip()
                                )
                                salvar_clientes_completos(df_clientes)

                                if atualizar_notas_cli:
                                    df_notas_sync = carregar_notas()
                                    if not df_notas_sync.empty:
                                        mask_sync = (
                                            df_notas_sync["Cliente"] == nome_antigo
                                        )
                                        if mask_sync.any():
                                            df_notas_sync.loc[
                                                mask_sync, "Cliente"
                                            ] = nome_novo_limpo
                                            df_notas_sync.loc[
                                                mask_sync, "CPF/CNPJ"
                                            ] = doc_novo_limpo
                                            salvar_notas_completas(df_notas_sync)

                                st.success("Dados do cliente atualizados com sucesso!")
                                st.rerun()
                            except Exception as e:
                                st.error(f"Erro ao atualizar cliente: {e}")

        # --- EXCLUIR CLIENTE ---
        with st.expander("Excluir um Cliente Cadastrado", expanded=False):
            opcoes_cli_del = {
                f"{r['Nome Cliente']} ({r['CPF/CNPJ']})": r["ID Cliente"]
                for _, r in df_clientes.sort_values(by="Nome Cliente").iterrows()
            }
            cli_del_sel = st.selectbox(
                "Selecione o cliente para remover:",
                list(opcoes_cli_del.keys()),
                key="sel_cli_excluir",
            )
            conf_del_cli = st.checkbox(
                "Confirmo a exclusão deste cliente do cadastro."
            )
            if st.button("Remover Cliente"):
                if conf_del_cli:
                    id_del = opcoes_cli_del[cli_del_sel]
                    df_clientes = df_clientes[
                        df_clientes["ID Cliente"] != id_del
                    ].reset_index(drop=True)
                    salvar_clientes_completos(df_clientes)
                    st.success("Cliente removido com sucesso!")
                    st.rerun()
                else:
                    st.warning("Marque a confirmação antes de remover.")


# ==========================================
# ABA 2: CADASTRAR NOVA NOTA FISCAL
# ==========================================
with aba_cadastro:
    df_clientes_atual = carregar_clientes()

    if df_clientes_atual.empty:
        st.warning(
            "Nenhum cliente cadastrado! Vá primeiro na aba '1. Cadastro de Clientes' para cadastrar seus clientes antes de lançar uma nota fiscal."
        )
    else:
        st.subheader("Dados da Nota Fiscal")

        df_cli_ordenado = df_clientes_atual.sort_values(by="Nome Cliente")
        mapa_cliente_doc = dict(
            zip(df_cli_ordenado["Nome Cliente"], df_cli_ordenado["CPF/CNPJ"])
        )
        mapa_cliente_tipo = dict(
            zip(df_cli_ordenado["Nome Cliente"], df_cli_ordenado["Tipo"])
        )
        lista_opcoes_clientes = ["-- Selecione um Cliente --"] + list(
            mapa_cliente_doc.keys()
        )

        col_sel1, col_sel2 = st.columns([2, 1])
        with col_sel1:
            cliente_selecionado = st.selectbox(
                "Cliente (Nome ou Razão Social) *",
                options=lista_opcoes_clientes,
                key="sel_cliente_nota",
            )
        with col_sel2:
            if cliente_selecionado != "-- Selecione um Cliente --":
                doc_auto = mapa_cliente_doc.get(cliente_selecionado, "")
                tipo_cli_sel = mapa_cliente_tipo.get(cliente_selecionado, "")
                rotulo_doc = (
                    "CPF (Preenchido Automaticamente)"
                    if tipo_cli_sel == "Pessoa Física"
                    else "CNPJ (Preenchido Automaticamente)"
                )
            else:
                doc_auto = ""
                rotulo_doc = "CPF / CNPJ (Preenchido Automaticamente)"

            st.text_input(
                rotulo_doc,
                value=doc_auto,
                disabled=True,
            )

        with st.form("form_nota_fiscal", clear_on_submit=True):
            col1, col2, col3 = st.columns(3)
            with col1:
                numero_nf = st.text_input(
                    "Número da Nota Fiscal *", placeholder="Ex: 000145"
                )
                pedido = st.text_input(
                    "Número do Pedido de Compras", placeholder="Ex: PC-2026-001"
                )
                status_inicial = st.selectbox(
                    "Status de Pagamento *",
                    options=["Em aberto", "Pago", "Cancelado"],
                    index=0,
                )

            with col2:
                data_emissao = st.date_input(
                    "Data de Emissão *", value=date.today(), format="DD/MM/YYYY"
                )
                valor_bruto = st.number_input(
                    "Valor Bruto (R$) *",
                    min_value=0.0,
                    format="%.2f",
                    step=100.0,
                )
                valor_liquido = st.number_input(
                    "Valor Líquido (R$) *",
                    min_value=0.0,
                    format="%.2f",
                    step=100.0,
                )

            with col3:
                data_vencimento = st.date_input(
                    "Data de Vencimento *",
                    value=date.today() + timedelta(days=30),
                    format="DD/MM/YYYY",
                )
                data_pgto_inicial = st.date_input(
                    "Data do Pagamento (Preencha se já estiver Pago)",
                    value=None,
                    format="DD/MM/YYYY",
                )
                arquivo_pdf = st.file_uploader(
                    "Anexar PDF da Nota Fiscal (Opcional)", type=["pdf"]
                )

            servico = st.text_input(
                "Descrição do Serviço Prestado",
                placeholder="Ex: Manutenção Elétrica",
            )

            btn_salvar = st.form_submit_button(
                "Salvar Nota Fiscal", type="primary"
            )

            if btn_salvar:
                if cliente_selecionado == "-- Selecione um Cliente --":
                    st.error("Selecione um Cliente cadastrado na lista acima.")
                elif not numero_nf.strip():
                    st.error("Preencha o Número da Nota Fiscal.")
                else:
                    try:
                        with st.spinner("Salvando nota e enviando anexo..."):
                            link_pdf = ""
                            if arquivo_pdf is not None:
                                link_pdf = enviar_pdf_apps_script(
                                    arquivo_pdf, numero_nf.strip()
                                )

                            data_pgto_str = ""
                            if status_inicial == "Pago":
                                dt_pg = (
                                    data_pgto_inicial
                                    if data_pgto_inicial
                                    else date.today()
                                )
                                data_pgto_str = dt_pg.strftime("%d/%m/%Y")

                            aba_notas_sheet, _ = conectar_planilha()
                            novo_id = datetime.now().strftime("%Y%m%d%H%M%S%f")[
                                :16
                            ]
                            nova_linha = [
                                novo_id,
                                numero_nf.strip(),
                                data_emissao.strftime("%d/%m/%Y"),
                                data_vencimento.strftime("%d/%m/%Y"),
                                status_inicial,
                                data_pgto_str,
                                cliente_selecionado,
                                doc_auto,
                                servico.strip(),
                                pedido.strip(),
                                f"{valor_bruto:.2f}",
                                f"{valor_liquido:.2f}",
                                st.session_state["usuario_logado"],
                                link_pdf,
                            ]
                            aba_notas_sheet.append_row(
                                nova_linha, value_input_option="USER_ENTERED"
                            )
                        st.success(
                            f"Nota Fiscal {numero_nf.strip()} para {cliente_selecionado} salva com sucesso!"
                        )
                    except Exception as e:
                        st.error(f"Erro ao salvar na planilha: {e}")


# ==========================================
# ABA 3: NOTAS SEPARADAS POR MÊS/ANO E STATUS
# ==========================================
with aba_consulta:
    if st.button("Atualizar Dados da Planilha", key="btn_atualizar_consulta"):
        st.rerun()

    df_notas_bruto = carregar_notas()

    if df_notas_bruto.empty:
        st.info("Nenhuma nota fiscal cadastrada até o momento.")
    else:
        df_notas = preparar_dataframe_com_competencia(df_notas_bruto)

        # --- ALERTA DE NOTAS VENCIDAS NO TOPO ---
        notas_vencidas = df_notas[
            df_notas["Situação"].str.startswith("🔴 Vencido")
        ]
        if not notas_vencidas.empty:
            total_vencido = notas_vencidas["Valor Líquido Num"].sum()
            st.error(
                f"Atenção: Você possui **{len(notas_vencidas)} nota(s) vencida(s)** totalizando **R$ {total_vencido:,.2f}** (líquido)!"
            )

        st.subheader("Filtrar por Competência e Status")
        col_f1, col_f2, col_f3, col_f4 = st.columns([1, 1, 1.2, 1.8])

        anos_disponiveis = sorted(
            [a for a in df_notas["Ano"].unique() if a > 0], reverse=True
        )
        opcoes_ano = ["Todos os Anos"] + [str(a) for a in anos_disponiveis]

        with col_f1:
            ano_selecionado = st.selectbox(
                "Ano de Emissão:",
                options=opcoes_ano,
                index=1 if len(opcoes_ano) > 1 else 0,
            )

        opcoes_mes = ["Todos os Meses"] + list(NOMES_MESES.values())
        with col_f2:
            mes_selecionado = st.selectbox(
                "Mês de Emissão:",
                options=opcoes_mes,
                index=0,
            )

        with col_f3:
            filtro_status = st.selectbox(
                "Status de Pagamento:",
                options=[
                    "Todos os Status",
                    "Em aberto (inclui vencidos)",
                    "Apenas Vencidos",
                    "Pago",
                    "Cancelado",
                ],
                index=0,
            )

        with col_f4:
            busca = st.text_input(
                "Buscar por NF, Cliente, CPF/CNPJ, Serviço ou Pedido:"
            )

        df_exibir = df_notas.copy()

        if ano_selecionado != "Todos os Anos":
            df_exibir = df_exibir[df_exibir["Ano"] == int(ano_selecionado)]

        if mes_selecionado != "Todos os Meses":
            df_exibir = df_exibir[df_exibir["Mês"] == mes_selecionado]

        if filtro_status == "Em aberto (inclui vencidos)":
            df_exibir = df_exibir[df_exibir["Status Pagamento"] == "Em aberto"]
        elif filtro_status == "Apenas Vencidos":
            df_exibir = df_exibir[
                df_exibir["Situação"].str.startswith("🔴 Vencido")
            ]
        elif filtro_status == "Pago":
            df_exibir = df_exibir[df_exibir["Status Pagamento"] == "Pago"]
        elif filtro_status == "Cancelado":
            df_exibir = df_exibir[df_exibir["Status Pagamento"] == "Cancelado"]

        if busca:
            filtro_texto = df_exibir.apply(
                lambda row: busca.lower() in str(row).lower(), axis=1
            )
            df_exibir = df_exibir[filtro_texto]

        # Métricas financeiras separadas por status no período
        df_ativas = df_exibir[df_exibir["Status Pagamento"] != "Cancelado"]
        total_bruto = df_ativas["Valor Bruto Num"].sum()
        total_liquido = df_ativas["Valor Líquido Num"].sum()
        total_pago = df_exibir[df_exibir["Status Pagamento"] == "Pago"][
            "Valor Líquido Num"
        ].sum()
        total_aberto = df_exibir[df_exibir["Status Pagamento"] == "Em aberto"][
            "Valor Líquido Num"
        ].sum()
        total_atraso = df_exibir[
            df_exibir["Situação"].str.startswith("🔴 Vencido")
        ]["Valor Líquido Num"].sum()

        m1, m2, m3, m4, m5 = st.columns(5)
        m1.metric(
            f"Total Bruto ({len(df_ativas)} notas)", f"R$ {total_bruto:,.2f}"
        )
        m2.metric("Total Líquido", f"R$ {total_liquido:,.2f}")
        m3.metric("Recebido (Pago)", f"R$ {total_pago:,.2f}")
        m4.metric("A Receber (Em aberto)", f"R$ {total_aberto:,.2f}")
        m5.metric("Em Atraso (Vencido)", f"R$ {total_atraso:,.2f}")

        # --- BAIXA RÁPIDA DE PAGAMENTO ---
        notas_pendentes_baixa = df_exibir[
            df_exibir["Status Pagamento"] == "Em aberto"
        ]
        if not notas_pendentes_baixa.empty:
            with st.expander(
                "Baixa Rápida: Marcar Nota como Paga", expanded=False
            ):
                opcoes_baixa = {
                    f"NF {r['Número NF']} | Venc: {r['Data Vencimento']} | {r['Cliente']} (Líq: R$ {r['Valor Líquido (R$)']})": r[
                        "ID"
                    ]
                    for _, r in notas_pendentes_baixa.iterrows()
                }
                cb1, cb2, cb3 = st.columns([3, 1.2, 1])
                with cb1:
                    nf_baixa_sel = st.selectbox(
                        "Selecione a nota recebida:",
                        list(opcoes_baixa.keys()),
                        key="sel_baixa_rapida",
                    )
                with cb2:
                    data_baixa = st.date_input(
                        "Data do Recebimento:",
                        value=date.today(),
                        format="DD/MM/YYYY",
                        key="dt_baixa_rapida",
                    )
                with cb3:
                    st.write("")
                    st.write("")
                    if st.button("Confirmar Pagamento", type="primary"):
                        id_b = opcoes_baixa[nf_baixa_sel]
                        df_todas_notas = carregar_notas()
                        idx_b = df_todas_notas[
                            df_todas_notas["ID"] == id_b
                        ].index[0]
                        df_todas_notas.loc[idx_b, "Status Pagamento"] = "Pago"
                        df_todas_notas.loc[idx_b, "Data Pagamento"] = (
                            data_baixa.strftime("%d/%m/%Y")
                        )
                        salvar_notas_completas(df_todas_notas)
                        st.success("Pagamento registrado com sucesso!")
                        st.rerun()

        # Resumo Mensal Agrupado
        if mes_selecionado == "Todos os Meses" and not df_ativas.empty:
            with st.expander("Ver Resumo Consolidado Mês a Mês", expanded=False):
                resumo_mensal = (
                    df_ativas.groupby(["Ano", "Mes_Num", "Mês"], as_index=False)
                    .agg(
                        Qtd_Notas=("ID", "count"),
                        Total_Bruto=("Valor Bruto Num", "sum"),
                        Total_Liquido=("Valor Líquido Num", "sum"),
                    )
                    .sort_values(by=["Ano", "Mes_Num"], ascending=[False, True])
                )
                resumo_mensal["Bruto (R$)"] = resumo_mensal["Total_Bruto"].apply(
                    lambda x: f"R$ {x:,.2f}"
                )
                resumo_mensal["Líquido (R$)"] = resumo_mensal[
                    "Total_Liquido"
                ].apply(lambda x: f"R$ {x:,.2f}")
                st.dataframe(
                    resumo_mensal[
                        ["Ano", "Mês", "Qtd_Notas", "Bruto (R$)", "Líquido (R$)"]
                    ],
                    use_container_width=True,
                    hide_index=True,
                )

        st.markdown("### Relação Detalhada das Notas Fiscais")
        colunas_visiveis = [
            "Situação",
            "Ano",
            "Mês",
            "Número NF",
            "Data Emissão",
            "Data Vencimento",
            "Data Pagamento",
            "Cliente",
            "CPF/CNPJ",
            "Serviço",
            "Pedido de Compra",
            "Valor Bruto (R$)",
            "Valor Líquido (R$)",
            "Lançado Por",
            "Link PDF",
        ]
        st.dataframe(
            df_exibir[colunas_visiveis],
            use_container_width=True,
            hide_index=True,
            column_config={
                "Link PDF": st.column_config.LinkColumn(
                    "Anexo PDF", display_text="Abrir PDF"
                )
            },
        )

        csv_download = (
            df_exibir[colunas_visiveis]
            .to_csv(index=False, sep=";")
            .encode("utf-8-sig")
        )
        nome_arq_csv = f"notas_{ano_selecionado}_{mes_selecionado[:2]}.csv".replace(
            " ", "_"
        )
        st.download_button(
            label="Baixar Tabela Filtrada (CSV / Excel)",
            data=csv_download,
            file_name=nome_arq_csv,
            mime="text/csv",
        )

        st.divider()
        st.subheader("Gráficos de Faturamento")

        if not df_ativas.empty:
            col_g1, col_g2 = st.columns(2)

            with col_g1:
                st.markdown("**Faturamento Mensal - Valor Bruto (por Emissão)**")
                df_grafico = df_ativas.dropna(subset=["Data_Emissao_dt"]).copy()
                if not df_grafico.empty:
                    df_grafico["Mês/Ano"] = df_grafico[
                        "Data_Emissao_dt"
                    ].dt.to_period("M")
                    faturamento_mensal = (
                        df_grafico.groupby("Mês/Ano")["Valor Bruto Num"]
                        .sum()
                        .sort_index()
                    )
                    faturamento_mensal.index = (
                        faturamento_mensal.index.strftime("%m/%Y")
                    )
                    st.bar_chart(faturamento_mensal)

            with col_g2:
                st.markdown("**Faturamento por Cliente - Valor Bruto (Top 10)**")
                faturamento_cliente = (
                    df_ativas.groupby("Cliente")["Valor Bruto Num"]
                    .sum()
                    .sort_values(ascending=False)
                    .head(10)
                )
                st.bar_chart(faturamento_cliente)


# ==========================================
# ABA 4: CÁLCULO DE IMPOSTOS (REGIME 2026 vs 2027+)
# ==========================================
with aba_impostos:
    st.subheader("Apuração e Cálculo de Impostos sobre Notas Emitidas")
    st.caption(
        "Notas canceladas são desconsideradas automaticamente. Até 2026 aplica PIS (0,65%) e COFINS (3,00%); a partir de 2027 substitui PIS e COFINS pela CBS (10,45%), mantendo IR (1,50%), CSLL (1,00%), INSS (11,00%) e ISS (5,00%)."
    )

    df_notas_imp_bruto = carregar_notas()

    if df_notas_imp_bruto.empty:
        st.info("Cadastre notas fiscais primeiro para calcular os impostos.")
    else:
        df_notas_imp = preparar_dataframe_com_competencia(df_notas_imp_bruto)
        df_notas_imp = df_notas_imp[
            df_notas_imp["Status Pagamento"] != "Cancelado"
        ]

        col_i1, col_i2, col_i3, col_i4 = st.columns([1, 1, 1.5, 1.5])
        anos_imp = sorted(
            [a for a in df_notas_imp["Ano"].unique() if a > 0], reverse=True
        )
        opcoes_ano_imp = ["Todos os Anos"] + [str(a) for a in anos_imp]

        with col_i1:
            ano_imp_sel = st.selectbox(
                "Ano de Competência:",
                options=opcoes_ano_imp,
                index=1 if len(opcoes_ano_imp) > 1 else 0,
                key="sel_ano_imposto",
            )

        opcoes_mes_imp = ["Todos os Meses"] + list(NOMES_MESES.values())
        with col_i2:
            mes_imp_sel = st.selectbox(
                "Mês de Competência:",
                options=opcoes_mes_imp,
                index=0,
                key="sel_mes_imposto",
            )

        with col_i3:
            clientes_imp = ["Todos os Clientes"] + sorted(
                df_notas_imp["Cliente"].unique().tolist()
            )
            cliente_imp_sel = st.selectbox(
                "Cliente (Opcional):",
                options=clientes_imp,
                key="sel_cli_imposto",
            )

        with col_i4:
            base_calculo_escolha = st.selectbox(
                "Base de Cálculo dos Impostos:",
                options=["Valor Bruto (R$)", "Valor Líquido (R$)"],
                index=0,
                key="sel_base_imposto",
            )

        with st.expander("Ajustar Alíquotas (%) se necessário", expanded=False):
            ca1, ca2, ca3, ca4, ca5, ca6, ca7 = st.columns(7)
            aliq_ir = ca1.number_input("IR (%)", value=1.50, step=0.05, format="%.2f")
            aliq_csll = ca2.number_input(
                "CSLL (%)", value=1.00, step=0.05, format="%.2f"
            )
            aliq_pis = ca3.number_input(
                "PIS até 2026 (%)", value=0.65, step=0.05, format="%.2f"
            )
            aliq_cofins = ca4.number_input(
                "COFINS até 2026 (%)", value=3.00, step=0.05, format="%.2f"
            )
            aliq_cbs = ca5.number_input(
                "CBS 2027+ (%)", value=10.45, step=0.05, format="%.2f"
            )
            aliq_inss = ca6.number_input(
                "INSS (%)", value=11.00, step=0.50, format="%.2f"
            )
            aliq_iss = ca7.number_input("ISS (%)", value=5.00, step=0.50, format="%.2f")

        df_calc = df_notas_imp.copy()
        if ano_imp_sel != "Todos os Anos":
            df_calc = df_calc[df_calc["Ano"] == int(ano_imp_sel)]
        if mes_imp_sel != "Todos os Meses":
            df_calc = df_calc[df_calc["Mês"] == mes_imp_sel]
        if cliente_imp_sel != "Todos os Clientes":
            df_calc = df_calc[df_calc["Cliente"] == cliente_imp_sel]

        if df_calc.empty:
            st.warning("Nenhuma nota ativa encontrada para o período selecionado.")
        else:
            st.markdown("**Selecione os impostos aplicáveis a estas notas:**")
            chk1, chk2, chk3, chk4, chk5, chk6 = st.columns(6)
            usar_ir = chk1.checkbox(f"IR ({aliq_ir:.2f}%)", value=True)
            usar_csll = chk2.checkbox(f"CSLL ({aliq_csll:.2f}%)", value=True)
            usar_pis_cofins = chk3.checkbox(
                f"PIS/COFINS ({aliq_pis + aliq_cofins:.2f}% até 2026)", value=True
            )
            usar_cbs = chk4.checkbox(f"CBS ({aliq_cbs:.2f}% 2027+)", value=True)
            usar_inss = chk5.checkbox(f"INSS ({aliq_inss:.2f}%)", value=True)
            usar_iss = chk6.checkbox(f"ISS ({aliq_iss:.2f}%)", value=True)

            eh_2027_ou_mais = df_calc["Ano"] >= 2027
            ate_2026 = ~eh_2027_ou_mais

            coluna_base_num = (
                "Valor Bruto Num"
                if base_calculo_escolha == "Valor Bruto (R$)"
                else "Valor Líquido Num"
            )
            df_calc["Base Cálculo (R$)"] = df_calc[coluna_base_num]

            df_calc["IR (R$)"] = (
                df_calc["Base Cálculo (R$)"] * (aliq_ir / 100.0) if usar_ir else 0.0
            )
            df_calc["CSLL (R$)"] = (
                df_calc["Base Cálculo (R$)"] * (aliq_csll / 100.0) if usar_csll else 0.0
            )
            df_calc["PIS (R$)"] = (
                df_calc["Base Cálculo (R$)"] * (aliq_pis / 100.0) * ate_2026
                if usar_pis_cofins
                else 0.0
            )
            df_calc["COFINS (R$)"] = (
                df_calc["Base Cálculo (R$)"] * (aliq_cofins / 100.0) * ate_2026
                if usar_pis_cofins
                else 0.0
            )
            df_calc["CBS (R$)"] = (
                df_calc["Base Cálculo (R$)"] * (aliq_cbs / 100.0) * eh_2027_ou_mais
                if usar_cbs
                else 0.0
            )
            df_calc["INSS (R$)"] = (
                df_calc["Base Cálculo (R$)"] * (aliq_inss / 100.0) if usar_inss else 0.0
            )
            df_calc["ISS (R$)"] = (
                df_calc["Base Cálculo (R$)"] * (aliq_iss / 100.0) if usar_iss else 0.0
            )

            df_calc["Total Impostos (R$)"] = (
                df_calc["IR (R$)"]
                + df_calc["CSLL (R$)"]
                + df_calc["PIS (R$)"]
                + df_calc["COFINS (R$)"]
                + df_calc["CBS (R$)"]
                + df_calc["INSS (R$)"]
                + df_calc["ISS (R$)"]
            )
            df_calc["Saldo Após Impostos (R$)"] = (
                df_calc["Base Cálculo (R$)"] - df_calc["Total Impostos (R$)"]
            )

            soma_base = df_calc["Base Cálculo (R$)"].sum()
            soma_ir = df_calc["IR (R$)"].sum()
            soma_csll = df_calc["CSLL (R$)"].sum()
            soma_pis = df_calc["PIS (R$)"].sum()
            soma_cofins = df_calc["COFINS (R$)"].sum()
            soma_cbs = df_calc["CBS (R$)"].sum()
            soma_inss = df_calc["INSS (R$)"].sum()
            soma_iss = df_calc["ISS (R$)"].sum()
            soma_impostos = df_calc["Total Impostos (R$)"].sum()
            soma_saldo = df_calc["Saldo Após Impostos (R$)"].sum()
            aliquota_total_efetiva = (
                (soma_impostos / soma_base * 100) if soma_base > 0 else 0.0
            )

            st.divider()
            st.markdown("### Resumo Consolidado de Impostos no Período")

            r1, r2, r3 = st.columns(3)
            r1.metric(f"Base ({base_calculo_escolha})", f"R$ {soma_base:,.2f}")
            r2.metric(
                f"Total de Impostos ({aliquota_total_efetiva:.2f}%)",
                f"R$ {soma_impostos:,.2f}",
            )
            r3.metric("Saldo Após Impostos", f"R$ {soma_saldo:,.2f}")

            t1, t2, t3, t4, t5, t6, t7 = st.columns(7)
            t1.metric("IR (1,50%)", f"R$ {soma_ir:,.2f}")
            t2.metric("CSLL (1,00%)", f"R$ {soma_csll:,.2f}")
            t3.metric("PIS (0,65%)", f"R$ {soma_pis:,.2f}")
            t4.metric("COFINS (3,00%)", f"R$ {soma_cofins:,.2f}")
            t5.metric("CBS (10,45%)", f"R$ {soma_cbs:,.2f}")
            t6.metric("INSS (11,00%)", f"R$ {soma_inss:,.2f}")
            t7.metric("ISS (5,00%)", f"R$ {soma_iss:,.2f}")

            st.divider()
            st.markdown("### Detalhamento Nota a Nota")

            df_tabela_imp = pd.DataFrame({
                "Número NF": df_calc["Número NF"],
                "Emissão": df_calc["Data Emissão"],
                "Cliente": df_calc["Cliente"],
                "Base Cálculo (R$)": df_calc["Base Cálculo (R$)"].map("{:.2f}".format),
                "IR (R$)": df_calc["IR (R$)"].map("{:.2f}".format),
                "CSLL (R$)": df_calc["CSLL (R$)"].map("{:.2f}".format),
                "PIS (R$)": df_calc["PIS (R$)"].map("{:.2f}".format),
                "COFINS (R$)": df_calc["COFINS (R$)"].map("{:.2f}".format),
                "CBS 2027+ (R$)": df_calc["CBS (R$)"].map("{:.2f}".format),
                "INSS (R$)": df_calc["INSS (R$)"].map("{:.2f}".format),
                "ISS (R$)": df_calc["ISS (R$)"].map("{:.2f}".format),
                "Total Impostos (R$)": df_calc["Total Impostos (R$)"].map(
                    "{:.2f}".format
                ),
                "Saldo Líquido (R$)": df_calc["Saldo Após Impostos (R$)"].map(
                    "{:.2f}".format
                ),
            })

            st.dataframe(df_tabela_imp, use_container_width=True, hide_index=True)

            csv_impostos = df_tabela_imp.to_csv(index=False, sep=";").encode(
                "utf-8-sig"
            )
            st.download_button(
                label="Exportar Relatório de Impostos (CSV / Excel)",
                data=csv_impostos,
                file_name=f"impostos_{ano_imp_sel}_{mes_imp_sel[:2]}.csv".replace(
                    " ", "_"
                ),
                mime="text/csv",
            )


# ==========================================
# ABA 5: EDITAR OU EXCLUIR NOTAS FISCAIS
# ==========================================
with aba_edicao:
    df_notas = carregar_notas()
    df_clientes_edit = carregar_clientes()

    if df_notas.empty:
        st.info("Nenhuma nota fiscal disponível para edição ou exclusão.")
    else:
        opcoes_edicao = {
            f"NF {row['Número NF']} | {row['Status Pagamento']} | Emissão: {row['Data Emissão']} | {row['Cliente']} (Bruto: R$ {row['Valor Bruto (R$)']})": row[
                "ID"
            ]
            for _, row in df_notas.iterrows()
        }

        selecao_edit = st.selectbox(
            "Selecione a Nota Fiscal:", list(opcoes_edicao.keys())
        )
        id_selecionado = opcoes_edicao[selecao_edit]
        indice = df_notas[df_notas["ID"] == id_selecionado].index[0]
        registro_atual = df_notas.loc[indice]

        mapa_cli_edit = dict(
            zip(df_clientes_edit["Nome Cliente"], df_clientes_edit["CPF/CNPJ"])
        )
        if (
            registro_atual["Cliente"]
            and registro_atual["Cliente"] not in mapa_cli_edit
        ):
            mapa_cli_edit[registro_atual["Cliente"]] = registro_atual["CPF/CNPJ"]

        lista_cli_edit = sorted(list(mapa_cli_edit.keys()))
        idx_cli_atual = (
            lista_cli_edit.index(registro_atual["Cliente"])
            if registro_atual["Cliente"] in lista_cli_edit
            else 0
        )

        st.subheader(f"Editando NF {registro_atual['Número NF']}")
        col_ec1, col_ec2 = st.columns([2, 1])
        with col_ec1:
            edit_cliente = st.selectbox(
                "Cliente (Nome ou Razão Social)",
                options=lista_cli_edit,
                index=idx_cli_atual,
                key="edit_sel_cliente",
            )
        with col_ec2:
            edit_doc_auto = mapa_cli_edit.get(
                edit_cliente, registro_atual["CPF/CNPJ"]
            )
            st.text_input(
                "CPF / CNPJ do Cliente", value=edit_doc_auto, disabled=True
            )

        with st.form("form_edicao"):
            c1, c2, c3 = st.columns(3)

            with c1:
                edit_nf = st.text_input(
                    "Número da Nota Fiscal", value=registro_atual["Número NF"]
                )
                edit_pedido = st.text_input(
                    "Número do Pedido de Compras",
                    value=registro_atual["Pedido de Compra"],
                )
                opcoes_st = ["Em aberto", "Pago", "Cancelado"]
                st_atual = (
                    registro_atual["Status Pagamento"]
                    if registro_atual["Status Pagamento"] in opcoes_st
                    else "Em aberto"
                )
                edit_status = st.selectbox(
                    "Status de Pagamento",
                    options=opcoes_st,
                    index=opcoes_st.index(st_atual),
                )

            with c2:
                try:
                    data_obj = datetime.strptime(
                        registro_atual["Data Emissão"], "%d/%m/%Y"
                    ).date()
                except ValueError:
                    data_obj = date.today()
                edit_data = st.date_input(
                    "Data de Emissão", value=data_obj, format="DD/MM/YYYY"
                )

                try:
                    val_bruto_atual = float(
                        str(registro_atual["Valor Bruto (R$)"]).replace(",", ".")
                    )
                except ValueError:
                    val_bruto_atual = 0.0
                edit_valor_bruto = st.number_input(
                    "Valor Bruto (R$)",
                    value=val_bruto_atual,
                    min_value=0.0,
                    format="%.2f",
                    step=100.0,
                )

                try:
                    val_liq_atual = float(
                        str(registro_atual["Valor Líquido (R$)"]).replace(
                            ",", "."
                        )
                    )
                except ValueError:
                    val_liq_atual = 0.0
                edit_valor_liquido = st.number_input(
                    "Valor Líquido (R$)",
                    value=val_liq_atual,
                    min_value=0.0,
                    format="%.2f",
                    step=100.0,
                )

            with c3:
                try:
                    venc_obj = datetime.strptime(
                        registro_atual["Data Vencimento"], "%d/%m/%Y"
                    ).date()
                except ValueError:
                    venc_obj = data_obj + timedelta(days=30)
                edit_vencimento = st.date_input(
                    "Data de Vencimento", value=venc_obj, format="DD/MM/YYYY"
                )

                try:
                    pgto_obj = (
                        datetime.strptime(
                            registro_atual["Data Pagamento"], "%d/%m/%Y"
                        ).date()
                        if registro_atual["Data Pagamento"]
                        else None
                    )
                except ValueError:
                    pgto_obj = None
                edit_data_pgto = st.date_input(
                    "Data do Pagamento", value=pgto_obj, format="DD/MM/YYYY"
                )

                novo_pdf_edit = st.file_uploader(
                    "Substituir/Anexar PDF (Opcional)", type=["pdf"]
                )

            edit_servico = st.text_input(
                "Serviço Prestado", value=registro_atual["Serviço"]
            )
            if registro_atual["Link PDF"]:
                st.caption(f"PDF atual vinculado: {registro_atual['Link PDF']}")

            btn_atualizar = st.form_submit_button("Salvar Alterações")

            if btn_atualizar:
                try:
                    with st.spinner("Atualizando dados..."):
                        link_pdf_final = registro_atual["Link PDF"]
                        if novo_pdf_edit is not None:
                            link_pdf_final = enviar_pdf_apps_script(
                                novo_pdf_edit, edit_nf.strip()
                            )

                        data_pgto_edit_str = ""
                        if edit_status == "Pago":
                            dt_pg_e = (
                                edit_data_pgto if edit_data_pgto else date.today()
                            )
                            data_pgto_edit_str = dt_pg_e.strftime("%d/%m/%Y")

                        df_notas.loc[indice, "Número NF"] = edit_nf.strip()
                        df_notas.loc[indice, "Data Emissão"] = (
                            edit_data.strftime("%d/%m/%Y")
                        )
                        df_notas.loc[indice, "Data Vencimento"] = (
                            edit_vencimento.strftime("%d/%m/%Y")
                        )
                        df_notas.loc[indice, "Status Pagamento"] = edit_status
                        df_notas.loc[indice, "Data Pagamento"] = data_pgto_edit_str
                        df_notas.loc[indice, "Cliente"] = edit_cliente
                        df_notas.loc[indice, "CPF/CNPJ"] = edit_doc_auto
                        df_notas.loc[indice, "Serviço"] = edit_servico.strip()
                        df_notas.loc[indice, "Pedido de Compra"] = (
                            edit_pedido.strip()
                        )
                        df_notas.loc[indice, "Valor Bruto (R$)"] = (
                            f"{edit_valor_bruto:.2f}"
                        )
                        df_notas.loc[indice, "Valor Líquido (R$)"] = (
                            f"{edit_valor_liquido:.2f}"
                        )
                        df_notas.loc[indice, "Link PDF"] = link_pdf_final

                        salvar_notas_completas(df_notas)
                    st.success("Alterações salvas no Google Sheets!")
                    st.rerun()
                except Exception as e:
                    st.error(f"Erro ao atualizar: {e}")

        st.divider()
        st.subheader("Zona de Exclusão")
        confirmar_exclusao = st.checkbox(
            "Confirmo que desejo excluir permanentemente esta nota fiscal."
        )
        if st.button("Excluir Nota Fiscal", type="primary"):
            if confirmar_exclusao:
                df_notas = df_notas.drop(index=indice).reset_index(drop=True)
                salvar_notas_completas(df_notas)
                st.success("Nota fiscal excluída com sucesso!")
                st.rerun()
            else:
                st.warning("Marque a caixa de confirmação antes de excluir.")
