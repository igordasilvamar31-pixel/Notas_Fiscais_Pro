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


def formatar_moeda_br(valor):
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def formatar_copia_br(valor):
    return f"{valor:.2f}".replace(".", ",")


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
                                f"Nota Fiscal {numero_nf.strip()} salva com sucesso!"
                            )
                            st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao salvar nota fiscal: {e}")


# ==========================================
# ABA 3: NOTAS POR MÊS/ANO E STATUS
# ==========================================
with aba_consulta:
    st.subheader("Consulta de Notas Emitidas por Competência e Situação")
    df_notas = carregar_notas()

    if df_notas.empty:
        st.info("Nenhuma nota fiscal cadastrada ainda.")
    else:
        df_proc = preparar_dataframe_com_competencia(df_notas)

        anos_disponiveis = sorted(
            [a for a in df_proc["Ano"].unique() if a > 0], reverse=True
        )
        opcoes_ano = ["Todos"] + [str(a) for a in anos_disponiveis]
        opcoes_mes = ["Todos"] + list(NOMES_MESES.values())
        opcoes_sit = [
            "Todas",
            "✅ Pago",
            "🟡 Em aberto",
            "🟡 Vence Hoje",
            "🔴 Vencidas",
            "❌ Cancelado",
        ]

        f1, f2, f3, f4 = st.columns(4)
        with f1:
            filtro_ano = st.selectbox("Ano de Emissão:", opcoes_ano, key="cons_ano")
        with f2:
            filtro_mes = st.selectbox("Mês de Emissão:", opcoes_mes, key="cons_mes")
        with f3:
            filtro_sit = st.selectbox("Situação:", opcoes_sit, key="cons_sit")
        with f4:
            filtro_busca = st.text_input(
                "Buscar (NF, Cliente, Pedido):", key="cons_busca"
            )

        df_filtrado = df_proc.copy()
        if filtro_ano != "Todos":
            df_filtrado = df_filtrado[df_filtrado["Ano"] == int(filtro_ano)]
        if filtro_mes != "Todos":
            df_filtrado = df_filtrado[df_filtrado["Mês"] == filtro_mes]
        if filtro_sit != "Todas":
            if filtro_sit == "🔴 Vencidas":
                df_filtrado = df_filtrado[
                    df_filtrado["Situação"].str.startswith("🔴 Vencido")
                ]
            else:
                df_filtrado = df_filtrado[df_filtrado["Situação"] == filtro_sit]
        if filtro_busca.strip():
            termo = filtro_busca.strip().lower()
            df_filtrado = df_filtrado[
                df_filtrado.apply(lambda r: termo in str(r).lower(), axis=1)
            ]

        notas_validas = df_filtrado[df_filtrado["Status Pagamento"] != "Cancelado"]
        total_bruto_cons = notas_validas["Valor Bruto Num"].sum()
        total_liq_cons = notas_validas["Valor Líquido Num"].sum()
        total_pago_cons = notas_validas[
            notas_validas["Status Pagamento"] == "Pago"
        ]["Valor Líquido Num"].sum()
        total_aberto_cons = notas_validas[
            notas_validas["Status Pagamento"] == "Em aberto"
        ]["Valor Líquido Num"].sum()

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Total Bruto (Ativas)", formatar_moeda_br(total_bruto_cons))
        m2.metric("Total Líquido (Ativas)", formatar_moeda_br(total_liq_cons))
        m3.metric("Total Recebido (Pago)", formatar_moeda_br(total_pago_cons))
        m4.metric("A Receber (Em aberto)", formatar_moeda_br(total_aberto_cons))

        colunas_exibir = [
            "Situação",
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
            df_filtrado[colunas_exibir],
            use_container_width=True,
            hide_index=True,
            column_config={
                "Link PDF": st.column_config.LinkColumn(
                    "Anexo PDF", display_text="Abrir PDF"
                )
            },
        )


# ==========================================
# ABA 4: CÁLCULO DE IMPOSTOS + CALCULADORA DA ANA
# ==========================================
with aba_impostos:
    # --- CALCULADORA RÁPIDA PARA A ANA PREENCHER NO PORTAL DO GOVERNO ---
    st.subheader("🧮 Calculadora Rápida para Emissão de Nota (Portal do Governo)")
    st.caption(
        "Digite o valor bruto do serviço abaixo para obter os impostos exatos e copiar com 1 clique para o aplicativo/site do governo."
    )

    col_ana1, col_ana2, col_ana3 = st.columns([2, 1, 1])
    with col_ana1:
        valor_bruto_ana = st.number_input(
            "Valor Bruto da Nota a Emitir (R$):",
            min_value=0.0,
            step=100.0,
            format="%.2f",
            key="valor_calc_ana",
        )
    with col_ana2:
        ano_ref_ana = st.selectbox(
            "Ano de Referência:",
            options=[2026, 2027],
            index=0,
            key="ano_calc_ana",
        )
    with col_ana3:
        st.write("")
        st.write("")
        reter_inss_ana = st.checkbox(
            "Reter INSS (11%)", value=False, key="inss_calc_ana"
        )

    if valor_bruto_ana > 0:
        iss_ana = round(valor_bruto_ana * 0.05, 2)
        ir_ana = round(valor_bruto_ana * 0.015, 2)
        csll_ana = round(valor_bruto_ana * 0.01, 2)
        inss_ana = round(valor_bruto_ana * 0.11, 2) if reter_inss_ana else 0.0

        if ano_ref_ana >= 2027:
            pis_ana = 0.0
            cofins_ana = 0.0
            cbs_ana = round(valor_bruto_ana * 0.1045, 2)
        else:
            pis_ana = round(valor_bruto_ana * 0.0065, 2)
            cofins_ana = round(valor_bruto_ana * 0.03, 2)
            cbs_ana = 0.0

        total_imp_ana = round(
            iss_ana + ir_ana + csll_ana + inss_ana + pis_ana + cofins_ana + cbs_ana,
            2,
        )
        liquido_ana = round(valor_bruto_ana - total_imp_ana, 2)

        st.markdown(
            "#### 📋 Valores calculados (clique no ícone de copiar no canto direito de cada caixa):"
        )

        k1, k2, k3, k4 = st.columns(4)
        with k1:
            st.markdown("**ISS (5,00%)**")
            st.code(formatar_copia_br(iss_ana), language=None)
        with k2:
            st.markdown("**IRRF (1,50%)**")
            st.code(formatar_copia_br(ir_ana), language=None)
        with k3:
            st.markdown("**CSLL (1,00%)**")
            st.code(formatar_copia_br(csll_ana), language=None)
        with k4:
            st.markdown("**INSS (11,00%)**")
            st.code(formatar_copia_br(inss_ana), language=None)

        if ano_ref_ana >= 2027:
            k5, k6, k7 = st.columns([1, 1, 2])
            with k5:
                st.markdown("**CBS 2027 (10,45%)**")
                st.code(formatar_copia_br(cbs_ana), language=None)
            with k6:
                st.markdown("**Total Impostos**")
                st.code(formatar_copia_br(total_imp_ana), language=None)
            with k7:
                st.metric("Valor Líquido da Nota", formatar_moeda_br(liquido_ana))
        else:
            k5, k6, k7, k8 = st.columns(4)
            with k5:
                st.markdown("**PIS (0,65%)**")
                st.code(formatar_copia_br(pis_ana), language=None)
            with k6:
                st.markdown("**COFINS (3,00%)**")
                st.code(formatar_copia_br(cofins_ana), language=None)
            with k7:
                st.markdown("**Total Impostos**")
                st.code(formatar_copia_br(total_imp_ana), language=None)
            with k8:
                st.metric("Valor Líquido da Nota", formatar_moeda_br(liquido_ana))

    st.divider()

    # --- APURAÇÃO MENSAL/ANUAL DAS NOTAS JÁ EMITIDAS ---
    st.subheader("Apuração de Impostos sobre Notas Emitidas (por Competência)")
    df_notas_imp = carregar_notas()

    if df_notas_imp.empty:
        st.info("Nenhuma nota fiscal lançada para apuração de impostos.")
    else:
        df_imp_proc = preparar_dataframe_com_competencia(df_notas_imp)
        df_imp_validas = df_imp_proc[
            df_imp_proc["Status Pagamento"] != "Cancelado"
        ].copy()

        anos_imp = sorted(
            [a for a in df_imp_validas["Ano"].unique() if a > 0], reverse=True
        )
        if not anos_imp:
            st.warning("Nenhuma nota com Data de Emissão válida encontrada.")
        else:
            ci1, ci2 = st.columns(2)
            with ci1:
                ano_imp_sel = st.selectbox(
                    "Selecione o Ano:", anos_imp, key="imp_ano_sel"
                )
            with ci2:
                meses_disp_imp = ["Todos os Meses"] + sorted(
                    df_imp_validas[df_imp_validas["Ano"] == ano_imp_sel]["Mês"]
                    .unique()
                    .tolist()
                )
                mes_imp_sel = st.selectbox(
                    "Selecione o Mês:", meses_disp_imp, key="imp_mes_sel"
                )

            df_periodo_imp = df_imp_validas[df_imp_validas["Ano"] == ano_imp_sel]
            if mes_imp_sel != "Todos os Meses":
                df_periodo_imp = df_periodo_imp[
                    df_periodo_imp["Mês"] == mes_imp_sel
                ]

            faturamento_bruto = df_periodo_imp["Valor Bruto Num"].sum()
            iss_total = faturamento_bruto * 0.05
            ir_total = faturamento_bruto * 0.015
            csll_total = faturamento_bruto * 0.01

            if ano_imp_sel >= 2027:
                pis_total = 0.0
                cofins_total = 0.0
                cbs_total = faturamento_bruto * 0.1045
            else:
                pis_total = faturamento_bruto * 0.0065
                cofins_total = faturamento_bruto * 0.03
                cbs_total = 0.0

            total_tributos = (
                iss_total + ir_total + csll_total + pis_total + cofins_total + cbs_total
            )

            r1, r2, r3, r4 = st.columns(4)
            r1.metric("Faturamento Bruto", formatar_moeda_br(faturamento_bruto))
            r2.metric("ISS (5,00%)", formatar_moeda_br(iss_total))
            r3.metric("IRPJ (1,50%)", formatar_moeda_br(ir_total))
            r4.metric("CSLL (1,00%)", formatar_moeda_br(csll_total))

            if ano_imp_sel >= 2027:
                r5, r6 = st.columns(2)
                r5.metric("CBS 2027 (10,45%)", formatar_moeda_br(cbs_total))
                r6.metric("Total Estimado Tributos", formatar_moeda_br(total_tributos))
            else:
                r5, r6, r7 = st.columns(3)
                r5.metric("PIS (0,65%)", formatar_moeda_br(pis_total))
                r6.metric("COFINS (3,00%)", formatar_moeda_br(cofins_total))
                r7.metric("Total Estimado Tributos", formatar_moeda_br(total_tributos))


# ==========================================
# ABA 5: EDITAR OU EXCLUIR NOTAS FISCAIS
# ==========================================
with aba_edicao:
    st.subheader("Editar ou Excluir Nota Fiscal")
    df_notas_ed = carregar_notas()

    if df_notas_ed.empty:
        st.info("Nenhuma nota fiscal cadastrada para editar ou excluir.")
    else:
        opcoes_nf_ed = {
            f"NF {r['Número NF']} - {r['Cliente']} (Emissão: {r['Data Emissão']} | Bruto: R$ {r['Valor Bruto (R$)']})": r[
                "ID"
            ]
            for _, r in df_notas_ed.iterrows()
        }

        nf_selecionada_label = st.selectbox(
            "Selecione a Nota Fiscal:",
            options=list(opcoes_nf_ed.keys()),
            key="sel_nf_editar",
        )
        id_nf_sel = opcoes_nf_ed[nf_selecionada_label]
        idx_nf = df_notas_ed[df_notas_ed["ID"] == id_nf_sel].index[0]
        reg_nf = df_notas_ed.loc[idx_nf]

        try:
            dt_emissao_atual = datetime.strptime(
                reg_nf["Data Emissão"], "%d/%m/%Y"
            ).date()
        except ValueError:
            dt_emissao_atual = date.today()

        try:
            dt_venc_atual = datetime.strptime(
                reg_nf["Data Vencimento"], "%d/%m/%Y"
            ).date()
        except ValueError:
            dt_venc_atual = date.today()

        try:
            dt_pgto_atual = (
                datetime.strptime(reg_nf["Data Pagamento"], "%d/%m/%Y").date()
                if reg_nf["Data Pagamento"].strip()
                else None
            )
        except ValueError:
            dt_pgto_atual = None

        status_opcoes = ["Em aberto", "Pago", "Cancelado"]
        idx_status_atual = (
            status_opcoes.index(reg_nf["Status Pagamento"])
            if reg_nf["Status Pagamento"] in status_opcoes
            else 0
        )

        with st.form(f"form_editar_nf_{id_nf_sel}"):
            e1, e2, e3 = st.columns(3)
            with e1:
                ed_numero_nf = st.text_input(
                    "Número da Nota Fiscal *", value=reg_nf["Número NF"]
                )
                ed_pedido = st.text_input(
                    "Número do Pedido de Compras", value=reg_nf["Pedido de Compra"]
                )
                ed_status = st.selectbox(
                    "Status de Pagamento *",
                    options=status_opcoes,
                    index=idx_status_atual,
                )

            with e2:
                ed_data_emissao = st.date_input(
                    "Data de Emissão *", value=dt_emissao_atual, format="DD/MM/YYYY"
                )
                ed_valor_bruto = st.number_input(
                    "Valor Bruto (R$) *",
                    min_value=0.0,
                    value=float(
                        str(reg_nf["Valor Bruto (R$)"]).replace(",", ".") or 0.0
                    ),
                    format="%.2f",
                    step=100.0,
                )
                ed_valor_liquido = st.number_input(
                    "Valor Líquido (R$) *",
                    min_value=0.0,
                    value=float(
                        str(reg_nf["Valor Líquido (R$)"]).replace(",", ".") or 0.0
                    ),
                    format="%.2f",
                    step=100.0,
                )

            with e3:
                ed_data_venc = st.date_input(
                    "Data de Vencimento *",
                    value=dt_venc_atual,
                    format="DD/MM/YYYY",
                )
                ed_data_pgto = st.date_input(
                    "Data do Pagamento",
                    value=dt_pgto_atual,
                    format="DD/MM/YYYY",
                )
                ed_novo_pdf = st.file_uploader(
                    "Substituir Anexo PDF (Opcional)", type=["pdf"]
                )

            ed_servico = st.text_input(
                "Descrição do Serviço Prestado", value=reg_nf["Serviço"]
            )

            btn_atualizar_nf = st.form_submit_button(
                "Salvar Alterações da Nota", type="primary"
            )

            if btn_atualizar_nf:
                if not ed_numero_nf.strip():
                    st.error("O Número da Nota Fiscal não pode ficar vazio.")
                else:
                    try:
                        with st.spinner("Atualizando nota fiscal..."):
                            link_pdf_final = reg_nf["Link PDF"]
                            if ed_novo_pdf is not None:
                                link_pdf_final = enviar_pdf_apps_script(
                                    ed_novo_pdf, ed_numero_nf.strip()
                                )

                            ed_pgto_str = ""
                            if ed_status == "Pago":
                                dt_p = ed_data_pgto if ed_data_pgto else date.today()
                                ed_pgto_str = dt_p.strftime("%d/%m/%Y")

                            df_notas_ed.loc[idx_nf, "Número NF"] = ed_numero_nf.strip()
                            df_notas_ed.loc[idx_nf, "Data Emissão"] = (
                                ed_data_emissao.strftime("%d/%m/%Y")
                            )
                            df_notas_ed.loc[idx_nf, "Data Vencimento"] = (
                                ed_data_venc.strftime("%d/%m/%Y")
                            )
                            df_notas_ed.loc[idx_nf, "Status Pagamento"] = ed_status
                            df_notas_ed.loc[idx_nf, "Data Pagamento"] = ed_pgto_str
                            df_notas_ed.loc[idx_nf, "Serviço"] = ed_servico.strip()
                            df_notas_ed.loc[idx_nf, "Pedido de Compra"] = (
                                ed_pedido.strip()
                            )
                            df_notas_ed.loc[idx_nf, "Valor Bruto (R$)"] = (
                                f"{ed_valor_bruto:.2f}"
                            )
                            df_notas_ed.loc[idx_nf, "Valor Líquido (R$)"] = (
                                f"{ed_valor_liquido:.2f}"
                            )
                            df_notas_ed.loc[idx_nf, "Link PDF"] = link_pdf_final

                            salvar_notas_completas(df_notas_ed)
                            st.success("Nota fiscal atualizada com sucesso!")
                            st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao atualizar nota: {e}")

        st.divider()
        with st.expander("Excluir esta Nota Fiscal", expanded=False):
            confirmar_exclusao_nf = st.checkbox(
                f"Confirmo que desejo excluir permanentemente a Nota Fiscal {reg_nf['Número NF']}."
            )
            if st.button("Excluir Nota Fiscal"):
                if confirmar_exclusao_nf:
                    df_notas_ed = df_notas_ed[
                        df_notas_ed["ID"] != id_nf_sel
                    ].reset_index(drop=True)
                    salvar_notas_completas(df_notas_ed)
                    st.success("Nota fiscal excluída com sucesso!")
                    st.rerun()
                else:
                    st.warning("Marque a caixa de confirmação antes de excluir.")
