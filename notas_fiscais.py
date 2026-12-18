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
    "Cliente",
    "CPF/CNPJ",
    "Serviço",
    "Pedido de Compra",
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

    # 1. Aba principal de Notas Fiscais (migra coluna CNPJ -> CPF/CNPJ automaticamente)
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

    # 2. Aba de Cadastro de Clientes (cria ou migra CNPJ -> Tipo + CPF/CNPJ)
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

aba_clientes, aba_cadastro, aba_consulta, aba_edicao = st.tabs([
    "1. Cadastro de Clientes",
    "2. Cadastrar Nova Nota",
    "3. Notas Emitidas e Gráficos",
    "4. Editar ou Excluir",
])

# ==========================================
# ABA 1: CADASTRO DE CLIENTES (PF E PJ)
# ==========================================
with aba_clientes:
    st.subheader("Cadastrar Novo Cliente")
    df_clientes = carregar_clientes()

    # Seletor fora do formulário para alternar rótulos instantaneamente
    tipo_pessoa = st.radio(
        "Tipo de Cliente:",
        options=["Pessoa Jurídica (CNPJ)", "Pessoa Física (CPF)"],
        horizontal=True,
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
                st.error(f"Preencha o {label_nome.replace(' *', '')} e o {label_doc.replace(' *', '')}.")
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

        with st.expander("Excluir um Cliente Cadastrado"):
            opcoes_cli_del = {
                f"{r['Nome Cliente']} ({r['CPF/CNPJ']})": r["ID Cliente"]
                for _, r in df_clientes.iterrows()
            }
            cli_del_sel = st.selectbox(
                "Selecione o cliente para remover:",
                list(opcoes_cli_del.keys()),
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

            with col2:
                data_emissao = st.date_input(
                    "Data de Emissão *", value=date.today(), format="DD/MM/YYYY"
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

                            aba_notas_sheet, _ = conectar_planilha()
                            novo_id = datetime.now().strftime("%Y%m%d%H%M%S%f")[
                                :16
                            ]
                            nova_linha = [
                                novo_id,
                                numero_nf.strip(),
                                data_emissao.strftime("%d/%m/%Y"),
                                data_vencimento.strftime("%d/%m/%Y"),
                                cliente_selecionado,
                                doc_auto,
                                servico.strip(),
                                pedido.strip(),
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
# ABA 3: CONSULTAR TABELA, FILTROS E GRÁFICOS
# ==========================================
with aba_consulta:
    if st.button("Atualizar Dados da Planilha"):
        st.rerun()

    df_notas = carregar_notas()

    if df_notas.empty:
        st.info("Nenhuma nota fiscal cadastrada até o momento.")
    else:
        st.subheader("Filtros de Pesquisa")
        col_f1, col_f2, col_f3, col_f4 = st.columns([2, 1, 1, 1])

        with col_f1:
            busca = st.text_input(
                "Buscar por Número NF, Cliente, CPF/CNPJ, Serviço ou Pedido:"
            )
        with col_f2:
            tipo_data_filtro = st.selectbox(
                "Filtrar período por:", ["Data Emissão", "Data Vencimento"]
            )

        datas_convertidas = pd.to_datetime(
            df_notas[tipo_data_filtro], format="%d/%m/%Y", errors="coerce"
        ).dt.date
        datas_validas = datas_convertidas.dropna()

        data_min_padrao = (
            datas_validas.min() if not datas_validas.empty else date.today()
        )
        data_max_padrao = (
            datas_validas.max() if not datas_validas.empty else date.today()
        )

        with col_f3:
            data_inicio = st.date_input(
                "Data Inicial:", value=data_min_padrao, format="DD/MM/YYYY"
            )
        with col_f4:
            data_fim = st.date_input(
                "Data Final:", value=data_max_padrao, format="DD/MM/YYYY"
            )

        mascara_data = (datas_convertidas >= data_inicio) & (
            datas_convertidas <= data_fim
        )
        df_exibir = df_notas[mascara_data].copy()

        if busca:
            filtro_texto = df_exibir.apply(
                lambda row: busca.lower() in str(row).lower(), axis=1
            )
            df_exibir = df_exibir[filtro_texto]

        df_exibir["Valor Numérico"] = (
            df_exibir["Valor Líquido (R$)"]
            .replace("", "0")
            .str.replace(",", ".")
            .astype(float)
        )

        total = df_exibir["Valor Numérico"].sum()
        qtd_notas = len(df_exibir)
        ticket_medio = total / qtd_notas if qtd_notas > 0 else 0.0

        m1, m2, m3 = st.columns(3)
        m1.metric("Notas no Período", f"{qtd_notas}")
        m2.metric("Total Líquido Filtrado", f"R$ {total:,.2f}")
        m3.metric("Ticket Médio", f"R$ {ticket_medio:,.2f}")

        colunas_visiveis = [c for c in COLUNAS_NOTAS if c != "ID"]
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
        st.download_button(
            label="Baixar Tabela Filtrada (CSV / Excel)",
            data=csv_download,
            file_name=f"notas_{data_inicio.strftime('%d-%m-%Y')}_a_{data_fim.strftime('%d-%m-%Y')}.csv",
            mime="text/csv",
        )

        st.divider()
        st.subheader("Gráficos de Faturamento")

        if not df_exibir.empty:
            col_g1, col_g2 = st.columns(2)

            with col_g1:
                st.markdown("**Faturamento Mensal (por Data de Emissão)**")
                df_grafico = df_exibir.copy()
                df_grafico["Data_dt"] = pd.to_datetime(
                    df_grafico["Data Emissão"], format="%d/%m/%Y", errors="coerce"
                )
                df_grafico = df_grafico.dropna(subset=["Data_dt"])

                if not df_grafico.empty:
                    df_grafico["Mês/Ano"] = df_grafico["Data_dt"].dt.to_period(
                        "M"
                    )
                    faturamento_mensal = (
                        df_grafico.groupby("Mês/Ano")["Valor Numérico"]
                        .sum()
                        .sort_index()
                    )
                    faturamento_mensal.index = (
                        faturamento_mensal.index.strftime("%m/%Y")
                    )
                    st.bar_chart(faturamento_mensal)

            with col_g2:
                st.markdown("**Faturamento por Cliente (Top 10)**")
                faturamento_cliente = (
                    df_exibir.groupby("Cliente")["Valor Numérico"]
                    .sum()
                    .sort_values(ascending=False)
                    .head(10)
                )
                st.bar_chart(faturamento_cliente)


# ==========================================
# ABA 4: EDITAR OU EXCLUIR REGISTROS
# ==========================================
with aba_edicao:
    df_notas = carregar_notas()
    df_clientes_edit = carregar_clientes()

    if df_notas.empty:
        st.info("Nenhuma nota fiscal disponível para edição ou exclusão.")
    else:
        opcoes_edicao = {
            f"NF {row['Número NF']} | Emissão: {row['Data Emissão']} | {row['Cliente']} (R$ {row['Valor Líquido (R$)']})": row[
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
                    val_atual = float(
                        str(registro_atual["Valor Líquido (R$)"]).replace(
                            ",", "."
                        )
                    )
                except ValueError:
                    val_atual = 0.0
                edit_valor = st.number_input(
                    "Valor Líquido (R$)",
                    value=val_atual,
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

                        df_notas.loc[indice, "Número NF"] = edit_nf.strip()
                        df_notas.loc[indice, "Data Emissão"] = (
                            edit_data.strftime("%d/%m/%Y")
                        )
                        df_notas.loc[indice, "Data Vencimento"] = (
                            edit_vencimento.strftime("%d/%m/%Y")
                        )
                        df_notas.loc[indice, "Cliente"] = edit_cliente
                        df_notas.loc[indice, "CPF/CNPJ"] = edit_doc_auto
                        df_notas.loc[indice, "Serviço"] = edit_servico.strip()
                        df_notas.loc[indice, "Pedido de Compra"] = (
                            edit_pedido.strip()
                        )
                        df_notas.loc[indice, "Valor Líquido (R$)"] = (
                            f"{edit_valor:.2f}"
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
