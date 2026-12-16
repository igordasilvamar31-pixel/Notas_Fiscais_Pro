from datetime import date, datetime, timedelta
import hmac
import io
import gspread
from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseUpload
import pandas as pd
import streamlit as st

st.set_page_config(page_title="Controle de Notas Fiscais", layout="wide")

ID_PLANILHA = "1QNRVz8m7SnhUigFVGUsVz20LaodAUudpdxnEifCAJYU"

COLUNAS = [
    "ID",
    "Número NF",
    "Data Emissão",
    "Data Vencimento",
    "Cliente",
    "CNPJ",
    "Serviço",
    "Pedido de Compra",
    "Valor Líquido (R$)",
    "Lançado Por",
    "Link PDF",
]


# ==========================================
# SISTEMA DE AUTENTICAÇÃO (MÚLTIPLOS USUÁRIOS)
# ==========================================
def verificar_login():
    if st.session_state.get("autenticado", False):
        return True

    st.title("Acesso Restrito - Controle de Notas Fiscais")

    usuarios = st.secrets.get("usuarios", {})
    senha_unica = st.secrets.get("app_password", "")

    if not usuarios and not senha_unica:
        st.error(
            "Nenhum usuário configurado nos Secrets. Adicione a seção [usuarios] nos Secrets do Streamlit."
        )
        st.stop()

    col1, col2, col3 = st.columns([1, 2, 1])
    with col2:
        with st.form("form_login"):
            if usuarios:
                lista_usuarios = list(usuarios.keys())
                usuario_selecionado = st.selectbox("Usuário:", lista_usuarios)
            else:
                usuario_selecionado = "Administrador"

            senha_digitada = st.text_input("Senha:", type="password")
            btn_entrar = st.form_submit_button("Entrar", type="primary")

            if btn_entrar:
                senha_correta = (
                    usuarios.get(usuario_selecionado, "")
                    if usuarios
                    else senha_unica
                )
                if senha_correta and hmac.compare_digest(
                    str(senha_digitada), str(senha_correta)
                ):
                    st.session_state["autenticado"] = True
                    st.session_state["usuario_logado"] = usuario_selecionado
                    st.rerun()
                else:
                    st.error("Usuário ou senha incorretos.")

    return False


if not verificar_login():
    st.stop()


# ==========================================
# CONEXÃO COM GOOGLE SHEETS E GOOGLE DRIVE
# ==========================================
@st.cache_resource
def conectar_servicos():
    escopos = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive",
    ]
    credenciais_dict = dict(st.secrets["gcp_service_account"])
    creds = Credentials.from_service_account_info(
        credenciais_dict, scopes=escopos
    )
    cliente_sheets = gspread.authorize(creds)
    aba = cliente_sheets.open_by_key(ID_PLANILHA).sheet1

    primeira_linha = aba.row_values(1)
    if not primeira_linha:
        aba.update(values=[COLUNAS], range_name="A1")

    servico_drive = build("drive", "v3", credentials=creds)
    return aba, servico_drive


def enviar_pdf_drive(arquivo_uploaded, numero_nf):
    if arquivo_uploaded is None:
        return ""

    id_pasta_drive = st.secrets.get("drive_folder_id", "").strip()
    if not id_pasta_drive:
        raise ValueError(
            "O 'drive_folder_id' não foi configurado nos Secrets do Streamlit."
        )

    _, servico_drive = conectar_servicos()

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    nf_limpa = str(numero_nf).replace("/", "-").replace(" ", "_")
    nome_arquivo = f"NF_{nf_limpa}_{timestamp}_{arquivo_uploaded.name}"

    metadados = {
        "name": nome_arquivo,
        "parents": [id_pasta_drive],
    }
    media = MediaIoBaseUpload(
        io.BytesIO(arquivo_uploaded.getvalue()),
        mimetype="application/pdf",
        resumable=True,
    )

    arquivo_criado = (
        servico_drive.files()
        .create(
            body=metadados,
            media_body=media,
            fields="id, webViewLink",
            supportsAllDrives=True,
        )
        .execute()
    )

    return arquivo_criado.get("webViewLink", "")


def carregar_dados():
    aba, _ = conectar_servicos()
    valores = aba.get_all_values()
    if len(valores) <= 1:
        return pd.DataFrame(columns=COLUNAS)

    cabecalho = valores[0]
    linhas = valores[1:]
    df = pd.DataFrame(linhas, columns=cabecalho).astype(str)

    atualizou_estrutura = False
    for col in COLUNAS:
        if col not in df.columns:
            df[col] = ""
            atualizou_estrutura = True

    df = df[COLUNAS]
    if atualizou_estrutura:
        salvar_planilha_completa(df)

    return df


def salvar_planilha_completa(df):
    aba, _ = conectar_servicos()
    aba.clear()
    dados_lista = [COLUNAS] + df[COLUNAS].values.tolist()
    aba.update(
        values=dados_lista, range_name="A1", value_input_option="USER_ENTERED"
    )


# ==========================================
# CABEÇALHO E USUÁRIO LOGADO
# ==========================================
usuario_atual = st.session_state.get("usuario_logado", "Usuário")

col_titulo, col_user = st.columns([5, 2])
with col_titulo:
    st.title("Controle de Notas Fiscais Emitidas")
with col_user:
    st.markdown(f"**Logado como:** `{usuario_atual}`")
    if st.button("Sair"):
        st.session_state["autenticado"] = False
        st.session_state["usuario_logado"] = ""
        st.rerun()

aba_cadastro, aba_consulta, aba_edicao = st.tabs([
    "Cadastrar Nova Nota",
    "Notas Emitidas e Gráficos",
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
            pedido = st.text_input(
                "Número do Pedido de Compras", placeholder="Ex: PC-2026-001"
            )

        with col2:
            data_emissao = st.date_input(
                "Data de Emissão *", value=date.today(), format="DD/MM/YYYY"
            )
            data_vencimento = st.date_input(
                "Data de Vencimento *",
                value=date.today() + timedelta(days=30),
                format="DD/MM/YYYY",
            )
            cnpj = st.text_input("CNPJ *", placeholder="00.000.000/0001-00")

        with col3:
            valor_liquido = st.number_input(
                "Valor Líquido (R$) *", min_value=0.0, format="%.2f", step=100.0
            )
            servico = st.text_input(
                "Descrição do Serviço Prestado",
                placeholder="Ex: Manutenção Elétrica",
            )
            st.text_input(
                "Responsável pelo Lançamento",
                value=usuario_atual,
                disabled=True,
            )

        arquivo_pdf = st.file_uploader(
            "Anexar PDF da Nota Fiscal (salvo no Google Drive)",
            type=["pdf"],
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
                    with st.spinner("Salvando nota e enviando PDF..."):
                        carregar_dados()
                        aba, _ = conectar_servicos()
                        link_pdf = enviar_pdf_drive(
                            arquivo_pdf, numero_nf.strip()
                        )
                        novo_id = datetime.now().strftime("%Y%m%d%H%M%S%f")[
                            :16
                        ]
                        nova_linha = [
                            novo_id,
                            numero_nf.strip(),
                            data_emissao.strftime("%d/%m/%Y"),
                            data_vencimento.strftime("%d/%m/%Y"),
                            cliente.strip(),
                            cnpj.strip(),
                            servico.strip(),
                            pedido.strip(),
                            f"{valor_liquido:.2f}",
                            usuario_atual,
                            link_pdf,
                        ]
                        aba.append_row(
                            nova_linha, value_input_option="USER_ENTERED"
                        )
                    st.success(
                        f"Nota Fiscal {numero_nf.strip()} salva por {usuario_atual}!"
                    )
                except Exception as e:
                    st.error(f"Erro ao salvar: {e}")

# ==========================================
# ABA 2: CONSULTAR TABELA, FILTROS E GRÁFICOS
# ==========================================
with aba_consulta:
    if st.button("Atualizar Dados da Planilha"):
        st.rerun()

    df_notas = carregar_dados()

    if df_notas.empty:
        st.info("Nenhuma nota fiscal cadastrada até o momento.")
    else:
        df_notas["_emissao_dt"] = pd.to_datetime(
            df_notas["Data Emissão"], format="%d/%m/%Y", errors="coerce"
        ).dt.date
        df_notas["_vencimento_dt"] = pd.to_datetime(
            df_notas["Data Vencimento"], format="%d/%m/%Y", errors="coerce"
        ).dt.date

        st.subheader("Filtros de Pesquisa")
        f_col1, f_col2, f_col3, f_col4 = st.columns([2, 1, 1, 1])

        with f_col1:
            busca = st.text_input(
                "Buscar por NF, Cliente, CNPJ, Serviço, Pedido ou Funcionário:"
            )
        with f_col2:
            tipo_data = st.selectbox(
                "Filtrar período por:",
                ["Data de Emissão", "Data de Vencimento"],
            )

        coluna_dt_filtro = (
            "_emissao_dt" if tipo_data == "Data de Emissão" else "_vencimento_dt"
        )
        datas_validas = df_notas[coluna_dt_filtro].dropna()
        data_min = (
            datas_validas.min() if not datas_validas.empty else date.today()
        )
        data_max = (
            datas_validas.max() if not datas_validas.empty else date.today()
        )

        with f_col3:
            data_inicio = st.date_input(
                "Data Inicial:", value=data_min, format="DD/MM/YYYY"
            )
        with f_col4:
            data_fim = st.date_input(
                "Data Final:", value=data_max, format="DD/MM/YYYY"
            )

        df_exibir = df_notas.copy()

        df_exibir = df_exibir[
            (df_exibir[coluna_dt_filtro].isna())
            | (
                (df_exibir[coluna_dt_filtro] >= data_inicio)
                & (df_exibir[coluna_dt_filtro] <= data_fim)
            )
        ]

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
            column_config={
                "Link PDF": st.column_config.LinkColumn(
                    "Anexo PDF", display_text="Abrir PDF"
                )
            },
        )

        df_exibir["_valor_num"] = (
            df_exibir["Valor Líquido (R$)"]
            .replace("", "0")
            .str.replace(",", ".")
            .astype(float)
        )
        total = df_exibir["_valor_num"].sum()
        qtd_notas = len(df_exibir)
        ticket_medio = total / qtd_notas if qtd_notas > 0 else 0.0

        m1, m2, m3 = st.columns(3)
        m1.metric("Quantidade de Notas", f"{qtd_notas}")
        m2.metric("Total Líquido no Período", f"R$ {total:,.2f}")
        m3.metric("Ticket Médio por Nota", f"R$ {ticket_medio:,.2f}")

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

        st.divider()
        st.subheader("Análise de Faturamento")

        g_col1, g_col2 = st.columns(2)

        with g_col1:
            st.markdown("**Faturamento Mensal (por Data de Emissão)**")
            df_graf_mes = df_exibir.dropna(subset=["_emissao_dt"]).copy()
            if not df_graf_mes.empty:
                df_graf_mes["Mês/Ano"] = pd.to_datetime(
                    df_graf_mes["_emissao_dt"]
                ).dt.strftime("%Y-%m")
                resumo_mensal = (
                    df_graf_mes.groupby("Mês/Ano")["_valor_num"]
                    .sum()
                    .sort_index()
                )
                st.bar_chart(resumo_mensal)
            else:
                st.caption("Sem datas de emissão válidas para gerar o gráfico.")

        with g_col2:
            st.markdown("**Faturamento por Cliente (Top 10)**")
            df_graf_cli = df_exibir[
                df_exibir["Cliente"].str.strip() != ""
            ].copy()
            if not df_graf_cli.empty:
                resumo_cliente = (
                    df_graf_cli.groupby("Cliente")["_valor_num"]
                    .sum()
                    .sort_values(ascending=False)
                    .head(10)
                )
                st.bar_chart(resumo_cliente)
            else:
                st.caption("Sem dados de clientes para gerar o gráfico.")

# ==========================================
# ABA 3: EDITAR OU EXCLUIR REGISTROS
# ==========================================
with aba_edicao:
    df_notas = carregar_dados()

    if df_notas.empty:
        st.info("Nenhuma nota fiscal disponível para edição ou exclusão.")
    else:
        opcoes_edicao = {
            f"NF {row['Número NF']} | Emissão: {row['Data Emissão']} | Venc: {row['Data Vencimento'] or 'N/D'} | {row['Cliente']} (R$ {row['Valor Líquido (R$)']})": row[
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
                edit_pedido = st.text_input(
                    "Número do Pedido de Compras",
                    value=registro_atual["Pedido de Compra"],
                )

            with c2:
                try:
                    data_em_obj = datetime.strptime(
                        registro_atual["Data Emissão"], "%d/%m/%Y"
                    ).date()
                except ValueError:
                    data_em_obj = date.today()
                edit_data_emissao = st.date_input(
                    "Data de Emissão", value=data_em_obj, format="DD/MM/YYYY"
                )

                try:
                    data_vc_obj = datetime.strptime(
                        registro_atual["Data Vencimento"], "%d/%m/%Y"
                    ).date()
                except ValueError:
                    data_vc_obj = data_em_obj + timedelta(days=30)
                edit_data_vencimento = st.date_input(
                    "Data de Vencimento", value=data_vc_obj, format="DD/MM/YYYY"
                )

                edit_cnpj = st.text_input("CNPJ", value=registro_atual["CNPJ"])

            with c3:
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
                st.caption(
                    f"Lançado por: **{registro_atual['Lançado Por'] or 'Não registrado'}**"
                )

            if registro_atual["Link PDF"]:
                st.markdown(
                    f"**PDF atual:** [Abrir arquivo no Google Drive]({registro_atual['Link PDF']})"
                )
            else:
                st.caption("**PDF atual:** Nenhum arquivo anexado")

            novo_pdf = st.file_uploader(
                "Substituir ou adicionar PDF (opcional):", type=["pdf"]
            )

            btn_atualizar = st.form_submit_button("Salvar Alterações")

            if btn_atualizar:
                try:
                    link_pdf_final = registro_atual["Link PDF"]
                    if novo_pdf is not None:
                        with st.spinner("Enviando novo PDF para o Drive..."):
                            link_pdf_final = enviar_pdf_drive(
                                novo_pdf, edit_nf.strip()
                            )

                    df_notas.loc[indice, "Número NF"] = edit_nf.strip()
                    df_notas.loc[indice, "Data Emissão"] = (
                        edit_data_emissao.strftime("%d/%m/%Y")
                    )
                    df_notas.loc[indice, "Data Vencimento"] = (
                        edit_data_vencimento.strftime("%d/%m/%Y")
                    )
                    df_notas.loc[indice, "Cliente"] = edit_cliente.strip()
                    df_notas.loc[indice, "CNPJ"] = edit_cnpj.strip()
                    df_notas.loc[indice, "Serviço"] = edit_servico.strip()
                    df_notas.loc[indice, "Pedido de Compra"] = (
                        edit_pedido.strip()
                    )
                    df_notas.loc[indice, "Valor Líquido (R$)"] = (
                        f"{edit_valor:.2f}"
                    )
                    df_notas.loc[indice, "Link PDF"] = link_pdf_final

                    salvar_planilha_completa(df_notas)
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
                salvar_planilha_completa(df_notas)
                st.success("Nota fiscal excluída com sucesso!")
                st.rerun()
            else:
                st.warning("Marque a caixa de confirmação antes de excluir.")
