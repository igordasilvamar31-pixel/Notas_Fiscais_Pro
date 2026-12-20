import streamlit as st
import pandas as pd
from datetime import date
import gspread
from google.oauth2.service_account import Credentials

# Configuração da Página
st.set_page_config(
    page_title="Sistema de Notas Fiscais",
    page_icon="🧾",
    layout="wide"
)

# --- TELA DE LOGIN ---
USUARIOS_PADRAO = {
    "ana": "1234",
    "admin": "1234"
}

def tela_login():
    st.markdown("<h2 style='text-align: center;'>🔐 Login - Sistema de Notas Fiscais</h2>", unsafe_allow_html=True)
    col_esq, col_centro, col_dir = st.columns([1, 1.5, 1])

    with col_centro:
        with st.form("form_login"):
            usuario = st.text_input("Usuário")
            senha = st.text_input("Senha", type="password")
            entrar = st.form_submit_button("Entrar", use_container_width=True)

            if entrar:
                usuarios_secrets = st.secrets.get("usuarios", USUARIOS_PADRAO)
                user_clean = usuario.strip().lower()
                if user_clean in usuarios_secrets and str(usuarios_secrets[user_clean]) == senha:
                    st.session_state["autenticado"] = True
                    st.session_state["usuario_logado"] = usuario.strip()
                    st.rerun()
                else:
                    st.error("Usuário ou senha inválidos.")

if not st.session_state.get("autenticado", False):
    tela_login()
    st.stop()

# --- CONEXÃO COM GOOGLE SHEETS ---
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive"
]

COLUNAS = [
    "ID", "Data_Emissao", "Numero_NF", "Cliente", "CNPJ_CPF",
    "Descricao", "Valor_Bruto", "Reter_INSS", "ISS", "IRRF",
    "CSLL", "INSS", "PIS", "COFINS", "CBS_2027",
    "Total_Impostos", "Valor_Liquido", "Status"
]

@st.cache_resource
def conectar_planilha():
    creds_dict = dict(st.secrets["gcp_service_account"])
    creds = Credentials.from_service_account_info(creds_dict, scopes=SCOPES)
    client = gspread.authorize(creds)
    sheet_url = st.secrets["SHEET_URL"]
    planilha = client.open_by_url(sheet_url)
    aba = planilha.sheet1

    cabecalho_atual = aba.row_values(1)
    if cabecalho_atual != COLUNAS:
        aba.update("A1:R1", [COLUNAS])
    return aba

def carregar_dados(aba):
    registros = aba.get_all_records()
    if not registros:
        return pd.DataFrame(columns=COLUNAS)
    df = pd.DataFrame(registros)
    for col in ["Valor_Bruto", "ISS", "IRRF", "CSLL", "INSS", "PIS", "COFINS", "CBS_2027", "Total_Impostos", "Valor_Liquido"]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)
    return df

def calcular_impostos(valor_bruto: float, ano: int, reter_inss: bool):
    iss = round(valor_bruto * 0.05, 2)
    irrf = round(valor_bruto * 0.015, 2)
    csll = round(valor_bruto * 0.01, 2)
    inss = round(valor_bruto * 0.11, 2) if reter_inss else 0.0

    if ano >= 2027:
        pis = 0.0
        cofins = 0.0
        cbs = round(valor_bruto * 0.1045, 2)
    else:
        pis = round(valor_bruto * 0.0065, 2)
        cofins = round(valor_bruto * 0.03, 2)
        cbs = 0.0

    total_impostos = round(iss + irrf + csll + inss + pis + cofins + cbs, 2)
    valor_liquido = round(valor_bruto - total_impostos, 2)

    return {
        "ISS": iss,
        "IRRF": irrf,
        "CSLL": csll,
        "INSS": inss,
        "PIS": pis,
        "COFINS": cofins,
        "CBS_2027": cbs,
        "Total_Impostos": total_impostos,
        "Valor_Liquido": valor_liquido
    }

def fmt_moeda(valor: float) -> str:
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

def fmt_copia_br(valor: float) -> str:
    return f"{valor:.2f}".replace(".", ",")

# --- BARRA LATERAL (USUÁRIO E SAIR) ---
with st.sidebar:
    st.write(f"👤 Usuário: **{st.session_state.get('usuario_logado', '')}**")
    if st.button("Sair / Logout", use_container_width=True):
        st.session_state["autenticado"] = False
        st.session_state["usuario_logado"] = ""
        st.rerun()

# --- INICIALIZAÇÃO ---
try:
    aba_sheets = conectar_planilha()
    df_notas = carregar_dados(aba_sheets)
except Exception as e:
    st.error(f"Erro ao conectar ao Google Sheets: {e}")
    st.stop()

st.title("🧾 Gestão de Notas Fiscais e Impostos")

aba1, aba2, aba3 = st.tabs([
    "🧮 Cálculo de Impostos (Emissão)",
    "➕ Lançar Nova Nota",
    "📊 Histórico e Relatórios"
])

# ==============================================================================
# ABA 1: CALCULADORA RÁPIDA PARA A ANA PREENCHER NO PORTAL DO GOVERNO
# ==============================================================================
with aba1:
    st.subheader("🧮 Calculadora Rápida para Emissão no Portal do Governo")
    st.caption("Digite o valor bruto do serviço para obter os impostos exatos e copiar com 1 clique para o site do governo.")

    col_val, col_ano, col_inss = st.columns([2, 1, 1])

    with col_val:
        valor_simulacao = st.number_input(
            "Valor Bruto do Serviço (R$)",
            min_value=0.0,
            step=100.0,
            format="%.2f",
            key="calc_rapida_ana"
        )

    with col_ano:
        ano_emissao = st.selectbox(
            "Ano de Referência",
            options=[2026, 2027],
            index=0,
            key="ano_calc_ana"
        )

    with col_inss:
        st.write("")
        st.write("")
        reter_inss_calc = st.checkbox("Reter INSS (11%)", value=False, key="inss_calc_ana")

    if valor_simulacao > 0:
        res = calcular_impostos(valor_simulacao, ano_emissao, reter_inss_calc)

        st.markdown("#### 📋 Valores para preencher no aplicativo/site do governo (clique no ícone à direita para copiar):")

        c1, c2, c3, c4 = st.columns(4)
        with c1:
            st.markdown("**ISS (5,00%)**")
            st.code(fmt_copia_br(res["ISS"]), language=None)
        with c2:
            st.markdown("**IRRF (1,50%)**")
            st.code(fmt_copia_br(res["IRRF"]), language=None)
        with c3:
            st.markdown("**CSLL (1,00%)**")
            st.code(fmt_copia_br(res["CSLL"]), language=None)
        with c4:
            st.markdown("**INSS (11,00%)**")
            st.code(fmt_copia_br(res["INSS"]), language=None)

        if ano_emissao >= 2027:
            c5, c6, c7 = st.columns([1, 1, 2])
            with c5:
                st.markdown("**CBS 2027 (10,45%)**")
                st.code(fmt_copia_br(res["CBS_2027"]), language=None)
            with c6:
                st.markdown("**Total Retenções/Impostos**")
                st.code(fmt_copia_br(res["Total_Impostos"]), language=None)
            with c7:
                st.metric("Valor Líquido da Nota", fmt_moeda(res["Valor_Liquido"]))
        else:
            c5, c6, c7, c8 = st.columns(4)
            with c5:
                st.markdown("**PIS (0,65%)**")
                st.code(fmt_copia_br(res["PIS"]), language=None)
            with c6:
                st.markdown("**COFINS (3,00%)**")
                st.code(fmt_copia_br(res["COFINS"]), language=None)
            with c7:
                st.markdown("**Total Retenções/Impostos**")
                st.code(fmt_copia_br(res["Total_Impostos"]), language=None)
            with c8:
                st.metric("Valor Líquido da Nota", fmt_moeda(res["Valor_Liquido"]))

        st.info("💡 Dica: Após emitir a nota no portal do governo, vá até a aba **➕ Lançar Nova Nota** para registrar na planilha.")
    else:
        st.info("Digite acima o **Valor Bruto do Serviço** para visualizar os impostos calculados.")

    st.divider()

    st.subheader("📑 Resumo de Impostos das Notas Lançadas")
    if df_notas.empty:
        st.write("Nenhuma nota fiscal cadastrada ainda.")
    else:
        notas_ativas = df_notas[df_notas["Status"] != "Cancelada"]
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Total Bruto Emitido", fmt_moeda(notas_ativas["Valor_Bruto"].sum()))
        m2.metric("Total ISS (5%)", fmt_moeda(notas_ativas["ISS"].sum()))
        m3.metric("Total Retenções Federais", fmt_moeda(
            notas_ativas["IRRF"].sum() + notas_ativas["CSLL"].sum() +
            notas_ativas["INSS"].sum() + notas_ativas["PIS"].sum() +
            notas_ativas["COFINS"].sum() + notas_ativas["CBS_2027"].sum()
        ))
        m4.metric("Total Líquido", fmt_moeda(notas_ativas["Valor_Liquido"].sum()))

# ==============================================================================
# ABA 2: LANÇAR NOVA NOTA FISCAL NO GOOGLE SHEETS
# ==============================================================================
with aba2:
    st.subheader("➕ Registrar Nota Fiscal Emitida")

    with st.form("form_nova_nota", clear_on_submit=True):
        col1, col2, col3 = st.columns(3)
        with col1:
            data_emissao = st.date_input("Data de Emissão", value=date.today())
        with col2:
            numero_nf = st.text_input("Número da NF-e")
        with col3:
            status_nf = st.selectbox("Status", ["Emitida", "Paga", "Pendente", "Cancelada"])

        col4, col5 = st.columns([2, 1])
        with col4:
            cliente = st.text_input("Nome / Razão Social do Cliente")
        with col5:
            cnpj_cpf = st.text_input("CNPJ / CPF")

        descricao = st.text_area("Descrição do Serviço")

        col6, col7 = st.columns([2, 1])
        with col6:
            valor_bruto_form = st.number_input("Valor Bruto (R$)", min_value=0.0, step=100.0, format="%.2f")
        with col7:
            st.write("")
            st.write("")
            reter_inss_form = st.checkbox("Reter INSS (11%) nesta nota")

        submitted = st.form_submit_button("💾 Salvar Nota Fiscal")

        if submitted:
            if not numero_nf or not cliente or valor_bruto_form <= 0:
                st.warning("Preencha o Número da NF, o Cliente e um Valor Bruto maior que zero.")
            else:
                impostos = calcular_impostos(valor_bruto_form, data_emissao.year, reter_inss_form)
                novo_id = int(df_notas["ID"].max()) + 1 if not df_notas.empty and "ID" in df_notas.columns else 1

                nova_linha = [
                    novo_id,
                    data_emissao.strftime("%Y-%m-%d"),
                    numero_nf.strip(),
                    cliente.strip(),
                    cnpj_cpf.strip(),
                    descricao.strip(),
                    valor_bruto_form,
                    "Sim" if reter_inss_form else "Não",
                    impostos["ISS"],
                    impostos["IRRF"],
                    impostos["CSLL"],
                    impostos["INSS"],
                    impostos["PIS"],
                    impostos["COFINS"],
                    impostos["CBS_2027"],
                    impostos["Total_Impostos"],
                    impostos["Valor_Liquido"],
                    status_nf
                ]
                aba_sheets.append_row(nova_linha)
                st.success(f"Nota Fiscal #{numero_nf} salva com sucesso!")
                st.rerun()

# ==============================================================================
# ABA 3: HISTÓRICO E RELATÓRIOS
# ==============================================================================
with aba3:
    st.subheader("📊 Notas Fiscais Registradas")
    if df_notas.empty:
        st.info("Nenhuma nota fiscal registrada na planilha.")
    else:
        filtro_status = st.multiselect(
            "Filtrar por Status",
            options=df_notas["Status"].unique().tolist(),
            default=df_notas["Status"].unique().tolist()
        )
        df_filtrado = df_notas[df_notas["Status"].isin(filtro_status)]
        st.dataframe(df_filtrado, use_container_width=True, hide_index=True)

        csv_dados = df_filtrado.to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            label="📥 Baixar Relatório em CSV",
            data=csv_dados,
            file_name=f"notas_fiscais_{date.today().strftime('%Y%m%d')}.csv",
            mime="text/csv"
        )
