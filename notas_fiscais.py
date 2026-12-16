from datetime import date, datetime
import hmac
import gspread
from google.oauth2.service_account import Credentials
import pandas as pd
import streamlit as st

st.set_page_config(page_title="Controle de Notas Fiscais", layout="wide")

ID_PLANILHA = "1QNRVz8m7SnhUigFVGUsVz20LaodAUudpdxnEifCAJYU"

COLUNAS = [
    "ID",
    "Número NF",
    "Data Emissão",
    "Cliente",
    "CNPJ",
    "Serviço",
    "Pedido de Compra",
    "Valor Líquido (R$)",
]


# ==========================================
# SISTEMA DE AUTENTICAÇÃO (LOGIN COM SENHA)
# ==========================================
def verificar_login():
    if st.session_state.get("autenticado", False):
        return True

    st.title("Acesso Restrito - Controle de Notas Fiscais")

    senha_configurada = st.secrets.get("app_password", "")
    if not senha_configurada:
        st.error(
            "Senha não configurada nos Secrets. Adicione 'app_password = "sua_senha"' no topo dos Secrets do Streamlit."
        )
        st.stop()

    col1, col2, col3 = st.columns([1, 2, 1])
    with col2:
        with st.form("form_login"):
            senha_digitada = st.text_input(
                "Digite a senha de acesso:", type="password"
            )
            btn_entrar = st.form_submit_button("Entrar", type="primary")

            if btn_entrar:
                if hmac.compare_digest(
                    str(senha_digitada), str(senha_configurada)
                ):
                    st.session_state["autenticado"] = True
                    st.rerun()
                else:
                    st.error("Senha incorreta. Tente novamente.")

    return False


if not verificar_login():
    st.stop()


# ==========================================
# CONEXÃO COM GOOGLE SHEETS
# ==========================================
@st.cache_resource
def conectar_sheets():
    escopos = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive",
    ]
    credenciais_dict = dict(st.secrets["gcp_service_account"])
    creds = Credentials.from_service_account_info(
        credenciais_dict, scopes=escopos
    )
    cliente = gspread.authorize(creds)
    aba = cliente.open_by_key(ID_PLANILHA).sheet1

    primeira_linha = aba.row_values(1)
    if not primeira_linha:
        aba.update(values=[COLUNAS], range_name="A1")

    return aba


def carregar_dados():
    aba = conectar_sheets()
    valores = aba.get_all_values()
    if len(valores) <= 1:
        return pd.DataFrame(columns=COLUNAS)

    cabecalho = valores[0]
    linhas = valores[1:]
    df = pd.DataFrame(linhas, columns=cabecalho).astype(str)

    for col in COLUNAS:
        if col not in df.columns:
            df[col] = ""
    return df[COLUNAS]


def salvar_planilha_completa(df):
    aba = conectar_sheets()
    aba.clear()
    dados_lista = [COLUNAS] + df[COLUNAS].values.tolist()
    aba.update(
        values=dados_lista, range_name="A1", value_input_option="USER_ENTERED"
    )


# ==========================================
# CABEÇALHO E BOTÃO DE SAIR
# ==========================================
col_titulo, col_sair = st.columns([6, 1])
with col_titulo:
    st.title("Controle de Notas Fiscais Emitidas")
with col_sair:
    st.write("")
    if st.button("Sair"):
        st.session_state["autenticado"] = False
        st.rerun()

aba_cadastro, aba_consulta, aba_edicao = st.tabs([
    "Cadastrar Nova Nota",
    "Notas Emitidas e Filtros",
    "Editar ou Excluir",
])

# ==========================================
# ABA 1: CADASTRAR NOVA NOTA FISCAL
# ==========================================
with aba_cadastro:
    with st.form("form_nota_fiscal", clear_on_submit=True):
        st.subheader("Dados da Nota Fiscal")

        col1, col2, col3 = st.columns(3)
        with col1:
            numero_nf = st.text_input(
                "Número da Nota Fiscal *", placeholder="Ex: 000145"
            )
            cliente = st.text_input(
                "Nome do Cliente *", placeholder="Ex: Empresa Exemplo Ltda"
            )

        with col2:
            data_emissao = st.date_input(
                "Data de Emissão *", value=date.today(), format="DD/MM/YYYY"
            )
            cnpj = st.text_input("CNPJ *", placeholder="00.000.000/0001-00")

        with col3:
            pedido = st.text_input(
                "Número do Pedido de Compras", placeholder="Ex: PC-2026-001"
            )
            valor_liquido = st.number_input(
                "Valor Líquido (R$) *", min_value=0.0, format="%.2f", step=100.0
            )

        servico = st.text_input(
            "Descrição do Serviço Prestado",
            placeholder="Ex: Manutenção Elétrica",
        )

        btn_salvar = st.form_submit_button(
            "Salvar Nota Fiscal", type="primary"
        )

        if btn_salvar:
            if (
                not numero_nf.strip()
                or not cliente.strip()
                or not cnpj.strip()
            ):
                st.error(
                    "Preencha os campos obrigatórios: Número da NF, Cliente e CNPJ."
                )
            else:
                try:
                    aba = conectar_sheets()
                    novo_id = datetime.now().strftime("%Y%m%d%H%M%S%f")[:16]
                    nova_linha = [
                        novo_id,
                        numero_nf.strip(),
                        data_emissao.strftime("%d/%m/%Y"),
                        cliente.strip(),
                        cnpj.strip(),
                        servico.strip(),
                        pedido.strip(),
                        f"{valor_liquido:.2f}",
                    ]
                    aba.append_row(
                        nova_linha, value_input_option="USER_ENTERED"
                    )
                    st.success(
                        f"Nota Fiscal {numero_nf.strip()} salva no Google Sheets!"
                    )
                except Exception as e:
                    st.error(f"Erro ao salvar na planilha: {e}")

# ==========================================
# ABA 2: CONSULTAR TABELA E FILTRAR POR PERÍODO
# ==========================================
with aba_consulta:
    if st.button("Atualizar Dados da Planilha"):
        st.rerun()

    df_notas = carregar_dados()

    if df_notas.empty:
        st.info("Nenhuma nota fiscal cadastrada até o momento.")
    else:
        df_notas["_data_dt"] = pd.to_datetime(
            df_notas["Data Emissão"], format="%d/%m/%Y", errors="coerce"
        ).dt.date

        datas_validas = df_notas["_data_dt"].dropna()
        data_min = datas_validas.min() if not datas_validas.empty else date.today()
        data_max = datas_validas.max() if not datas_validas.empty else date.today()

        st.subheader("Filtros de Pesquisa")
        f_col1, f_col2, f_col3 = st.columns([2, 1, 1])

        with f_col1:
            busca = st.text_input(
                "Buscar por Número NF, Cliente, CNPJ, Serviço ou Pedido:"
            )
        with f_col2:
            data_inicio = st.date_input(
                "Data Inicial:", value=data_min, format="DD/MM/YYYY"
            )
        with f_col3:
            data_fim = st.date_input(
                "Data Final:", value=data_max, format="DD/MM/YYYY"
            )

        df_exibir = df_notas.copy()

        # Filtro por período
        df_exibir = df_exibir[
            (df_exibir["_data_dt"].isna())
            | (
                (df_exibir["_data_dt"] >= data_inicio)
                & (df_exibir["_data_dt"] <= data_fim)
            )
        ]

        # Filtro por texto
        if busca:
            filtro_texto = df_exibir[COLUNAS].apply(
                lambda row: busca.lower() in str(row).lower(), axis=1
            )
            df_exibir = df_exibir[filtro_texto]

        colunas_visiveis = [c for c in COLUNAS if c != "ID"]
        st.dataframe(
            df_exibir[colunas_visiveis],
            use_container_width=True,
            hide_index=True,
        )

        # Resumo financeiro do período filtrado
        valores_num = (
            df_exibir["Valor Líquido (R$)"]
            .replace("", "0")
            .str.replace(",", ".")
            .astype(float)
        )
        total = valores_num.sum()
        qtd_notas = len(df_exibir)

        m1, m2 = st.columns(2)
        m1.metric("Quantidade de Notas no Período", f"{qtd_notas}")
        m2.metric("Total Líquido no Período", f"R$ {total:,.2f}")

        csv_download = (
            df_exibir[colunas_visiveis]
            .to_csv(index=False, sep=";")
            .encode("utf-8-sig")
        )
        st.download_button(
            label="Baixar Tabela Filtrada (CSV / Excel)",
            data=csv_download,
            file_name=f"notas_fiscais_{data_inicio}_a_{data_fim}.csv",
            mime="text/csv",
        )

# ==========================================
# ABA 3: EDITAR OU EXCLUIR REGISTROS
# ==========================================
with aba_edicao:
    df_notas = carregar_dados()

    if df_notas.empty:
        st.info("Nenhuma nota fiscal disponível para edição ou exclusão.")
    else:
        opcoes_edicao = {
            f"NF {row['Número NF']} | {row['Data Emissão']} | {row['Cliente']} (R$ {row['Valor Líquido (R$)']})": row[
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

        with st.form("form_edicao"):
            st.subheader(f"Editando NF {registro_atual['Número NF']}")
            c1, c2, c3 = st.columns(3)

            with c1:
                edit_nf = st.text_input(
                    "Número da Nota Fiscal", value=registro_atual["Número NF"]
                )
                edit_cliente = st.text_input(
                    "Nome do Cliente", value=registro_atual["Cliente"]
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
                edit_cnpj = st.text_input("CNPJ", value=registro_atual["CNPJ"])

            with c3:
                edit_pedido = st.text_input(
                    "Número do Pedido de Compras",
                    value=registro_atual["Pedido de Compra"],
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

            edit_servico = st.text_input(
                "Serviço Prestado", value=registro_atual["Serviço"]
            )
            btn_atualizar = st.form_submit_button("Salvar Alterações")

            if btn_atualizar:
                df_notas.loc[indice, "Número NF"] = edit_nf.strip()
                df_notas.loc[indice, "Data Emissão"] = edit_data.strftime(
                    "%d/%m/%Y"
                )
                df_notas.loc[indice, "Cliente"] = edit_cliente.strip()
                df_notas.loc[indice, "CNPJ"] = edit_cnpj.strip()
                df_notas.loc[indice, "Serviço"] = edit_servico.strip()
                df_notas.loc[indice, "Pedido de Compra"] = edit_pedido.strip()
                df_notas.loc[indice, "Valor Líquido (R$)"] = (
                    f"{edit_valor:.2f}"
                )

                salvar_planilha_completa(df_notas)
                st.success("Alterações salvas no Google Sheets!")
                st.rerun()

        st.divider()
        st.subheader("Zona de Exclusão")
        confirmar_exclusao = st.checkbox(
            "Confirmo que desejo excluir permanentemente esta nota fiscal."
        )
        if st.button("Excluir Nota Fiscal", type="primary"):
            if confirmar_exclusao:
                df_notas = df_notas.drop(index=indice).reset_index(drop=True)
                salvar_planilha_completa(df_notas)
                st.success("Nota fiscal excluída com sucesso!")
                st.rerun()
            else:
                st.warning("Marque a caixa de confirmação antes de excluir.")
