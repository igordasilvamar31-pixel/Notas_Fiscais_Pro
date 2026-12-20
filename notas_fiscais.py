import streamlit as st
import pandas as pd
import hashlib
import json
import unicodedata
from datetime import date
import gspread
from google.oauth2.service_account import Credentials

# Configuração da Página
st.set_page_config(
    page_title="Sistema de Notas Fiscais",
    page_icon="🧾",
    layout="wide"
)

# --- FUNÇÃO AUXILIAR PARA NORMALIZAR NOMES DE COLUNAS ---
def normalizar_texto(txt: str) -> str:
    txt = str(txt).strip().lower()
    txt = unicodedata.normalize("NFKD", txt).encode("ASCII", "ignore").decode("ASCII")
    for ch in [" ", "-", "/", "(", ")", "%", "."]:
        txt = txt.replace(ch, "_")
    while "__" in txt:
        txt = txt.replace("__", "_")
    return txt.strip("_")

# --- CARREGAMENTO FLEXÍVEL DE USUÁRIOS DOS SECRETS ---
def obter_usuarios_secrets():
    usuarios = {}

    for secao in ["usuarios", "users", "credentials", "logins", "auth", "passwords"]:
        if secao in st.secrets:
            dados = st.secrets[secao]
            if hasattr(dados, "items"):
                for k, v in dados.items():
                    if isinstance(v, dict) or hasattr(v, "items"):
                        u_nome = str(v.get("usuario") or v.get("user") or v.get("username") or k).strip()
                        u_senha = str(v.get("senha") or v.get("password") or v.get("pass") or "").strip()
                        if u_senha:
                            usuarios[u_nome.lower()] = {"nome": u_nome, "senha": u_senha}
                    else:
                        u_nome = str(k).strip()
                        usuarios[u_nome.lower()] = {"nome": u_nome, "senha": str(v).strip()}

    if not usuarios:
        if "usuario" in st.secrets and "senha" in st.secrets:
            u_nome = str(st.secrets["usuario"]).strip()
            usuarios[u_nome.lower()] = {"nome": u_nome, "senha": str(st.secrets["senha"]).strip()}
        elif "username" in st.secrets and "password" in st.secrets:
            u_nome = str(st.secrets["username"]).strip()
            usuarios[u_nome.lower()] = {"nome": u_nome, "senha": str(st.secrets["password"]).strip()}

    return usuarios

def verificar_senha(senha_digitada: str, senha_salva: str) -> bool:
    s_dig = senha_digitada.strip()
    s_salva = senha_salva.strip()
    if s_dig == s_salva:
        return True
    if hashlib.sha256(s_dig.encode()).hexdigest().lower() == s_salva.lower():
        return True
    return False

def tela_login():
    st.markdown("<h2 style='text-align: center;'>🔐 Acesso ao Sistema de Notas Fiscais</h2>", unsafe_allow_html=True)
    col_esq, col_centro, col_dir = st.columns([1, 1.4, 1])

    usuarios_map = obter_usuarios_secrets()

    with col_centro:
        with st.form("form_login"):
            if usuarios_map:
                opcoes_nomes = [dados["nome"] for dados in usuarios_map.values()]
                usuario_escolhido = st.selectbox("Usuário", options=opcoes_nomes)
            else:
                usuario_escolhido = st.text_input("Usuário")

            senha_digitada = st.text_input("Senha", type="password")
            entrar = st.form_submit_button("Entrar", use_container_width=True)

            if entrar:
                chave = usuario_escolhido.strip().lower()
                if chave in usuarios_map and verificar_senha(senha_digitada, usuarios_map[chave]["senha"]):
                    st.session_state["autenticado"] = True
                    st.session_state["usuario_logado"] = usuarios_map[chave]["nome"]
                    st.rerun()
                elif not usuarios_map and senha_digitada == st.secrets.get("APP_PASSWORD", "1234"):
                    st.session_state["autenticado"] = True
                    st.session_state["usuario_logado"] = usuario_escolhido.strip() or "Usuário"
                    st.rerun()
                else:
                    st.error("Usuário ou senha inválidos.")

if not st.session_state.get("autenticado", False):
    tela_login()
    st.stop()

# --- CONEXÃO FLEXÍVEL COM GOOGLE SHEETS ---
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive"
]

COLUNAS_PADRAO = [
    "ID", "Data_Emissao", "Numero_NF", "Cliente", "CNPJ_CPF",
    "Descricao", "Valor_Bruto", "Reter_INSS", "ISS", "IRRF",
    "CSLL", "INSS", "PIS", "COFINS", "CBS_2027",
    "Total_Impostos", "Valor_Liquido", "Status"
]

def obter_credenciais_google():
    for chave_gcp in ["gcp_service_account", "google_credentials", "service_account", "gcp", "google"]:
        if chave_gcp in st.secrets:
            val = st.secrets[chave_gcp]
            if isinstance(val, str):
                return json.loads(val)
            return dict(val)

    if "private_key" in st.secrets and "client_email" in st.secrets:
        return dict(st.secrets)

    raise KeyError("Credenciais da conta de serviço do Google não encontradas nos Secrets.")

def abrir_planilha_flexivel(client):
    chaves_url = [
        "SHEET_URL", "sheet_url", "SPREADSHEET_URL", "spreadsheet_url",
        "URL_PLANILHA", "url_planilha", "GOOGLE_SHEET_URL", "google_sheet_url", "url"
    ]
    for chave in chaves_url:
        if chave in st.secrets and str(st.secrets[chave]).strip().startswith("http"):
            return client.open_by_url(str(st.secrets[chave]).strip())

    chaves_id = [
        "SHEET_ID", "sheet_id", "SPREADSHEET_ID", "spreadsheet_id",
        "ID_PLANILHA", "id_planilha", "GOOGLE_SHEET_ID", "google_sheet_id"
    ]
    for chave in chaves_id:
        if chave in st.secrets and str(st.secrets[chave]).strip():
            return client.open_by_key(str(st.secrets[chave]).strip())

    chaves_nome = [
        "SHEET_NAME", "sheet_name", "SPREADSHEET_NAME", "spreadsheet_name",
        "NOME_PLANILHA", "nome_planilha", "PLANILHA", "planilha"
    ]
    for chave in chaves_nome:
        if chave in st.secrets and str(st.secrets[chave]).strip():
            return client.open(str(st.secrets[chave]).strip())

    for secao in ["gsheets", "sheets", "google_sheets", "planilha"]:
        if secao in st.secrets and hasattr(st.secrets[secao], "items"):
            sec = st.secrets[secao]
            for k in ["url", "sheet_url", "spreadsheet_url", "SHEET_URL"]:
                if k in sec:
                    return client.open_by_url(str(sec[k]).strip())
            for k in ["id", "sheet_id", "spreadsheet_id", "SHEET_ID"]:
                if k in sec:
                    return client.open_by_key(str(sec[k]).strip())
            for k in ["name", "sheet_name", "spreadsheet_name", "SHEET_NAME"]:
                if k in sec:
                    return client.open(str(sec[k]).strip())

    planilhas_disponiveis = client.openall()
    if planilhas_disponiveis:
        for p in planilhas_disponiveis:
            if "nota" in p.title.lower() or "fiscal" in p.title.lower():
                return p
        return planilhas_disponiveis[0]

    raise ValueError("Nenhuma planilha encontrada. Compartilhe a planilha do Google Sheets com o e-mail da conta de serviço ou adicione SHEET_URL nos Secrets.")

@st.cache_resource
def conectar_planilha():
    creds_dict = obter_credenciais_google()
    creds = Credentials.from_service_account_info(creds_dict, scopes=SCOPES)
    client = gspread.authorize(creds)
    planilha = abrir_planilha_flexivel(client)
    aba = planilha.sheet1

    cabecalho_atual = aba.row_values(1)
    if not cabecalho_atual:
        aba.update("A1:R1", [COLUNAS_PADRAO])
    return aba

def limpar_numero_br(serie: pd.Series) -> pd.Series:
    def converter(val):
        if pd.isna(val) or val == "":
            return 0.0
        if isinstance(val, (int, float)):
            return float(val)
        s = str(val).replace("R$", "").strip()
        if "," in s and "." in s:
            s = s.replace(".", "").replace(",", ".")
        elif "," in s:
            s = s.replace(",", ".")
        try:
            return float(s)
        except ValueError:
            return 0.0
    return serie.apply(converter)

def carregar_dados(aba):
    valores = aba.get_all_values()
    if not valores or len(valores) < 2:
        return pd.DataFrame(columns=COLUNAS_PADRAO), []

    cabecalho_original = valores[0]
    linhas = valores[1:]
    df = pd.DataFrame(linhas, columns=cabecalho_original)

    # Remove colunas totalmente vazias sem nome
    df = df.loc[:, [str(c).strip() != "" for c in df.columns]]

    # Mapeamento inteligente de colunas existentes na planilha do usuário
    apelidos = {
        "ID": ["id", "codigo", "cod"],
        "Data_Emissao": ["data_emissao", "data", "emissao", "dt_emissao"],
        "Numero_NF": ["numero_nf", "numero", "nf", "nfe", "nota", "numero_nota", "num_nf"],
        "Cliente": ["cliente", "tomador", "razao_social", "nome_cliente", "empresa"],
        "CNPJ_CPF": ["cnpj_cpf", "cnpj", "cpf", "documento"],
        "Descricao": ["descricao", "servico", "historico", "discriminacao"],
        "Valor_Bruto": ["valor_bruto", "valor", "bruto", "valor_total", "valor_servico"],
        "Reter_INSS": ["reter_inss", "retencao_inss", "com_inss"],
        "ISS": ["iss", "valor_iss"],
        "IRRF": ["irrf", "ir", "valor_ir", "valor_irrf"],
        "CSLL": ["csll", "valor_csll"],
        "INSS": ["inss", "valor_inss"],
        "PIS": ["pis", "valor_pis"],
        "COFINS": ["cofins", "valor_cofins"],
        "CBS_2027": ["cbs_2027", "cbs", "valor_cbs"],
        "Total_Impostos": ["total_impostos", "impostos", "total_retencoes", "retencoes"],
        "Valor_Liquido": ["valor_liquido", "liquido", "valor_liq"],
        "Status": ["status", "situacao", "estado"]
    }

    mapa_renomear = {}
    for col_real in df.columns:
        norm = normalizar_texto(col_real)
        for col_padrao, lista_apelidos in apelidos.items():
            if norm in lista_apelidos and col_padrao not in mapa_renomear.values():
                mapa_renomear[col_real] = col_padrao
                break

    df = df.rename(columns=mapa_renomear)

    # Garante que todas as colunas esperadas existam no DataFrame sem gerar KeyError
    for col in COLUNAS_PADRAO:
        if col not in df.columns:
            if col == "Status":
                df[col] = "Emitida"
            elif col in ["Valor_Bruto", "ISS", "IRRF", "CSLL", "INSS", "PIS", "COFINS", "CBS_2027", "Total_Impostos", "Valor_Liquido"]:
                df[col] = 0.0
            else:
                df[col] = ""

    # Converte colunas numéricas com segurança (suporta formato R$ 1.234,56)
    cols_numericas = ["Valor_Bruto", "ISS", "IRRF", "CSLL", "INSS", "PIS", "COFINS", "CBS_2027", "Total_Impostos", "Valor_Liquido"]
    for col in cols_numericas:
        df[col] = limpar_numero_br(df[col])

    # Preenche Status vazios como "Emitida"
    df["Status"] = df["Status"].replace("", "Emitida").fillna("Emitida")

    return df, cabecalho_original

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

# --- CABEÇALHO E BARRA LATERAL ---
usuario_atual = st.session_state.get("usuario_logado", "Usuário")

with st.sidebar:
    st.markdown(f"### 👤 Olá, **{usuario_atual}**!")
    st.caption("Sessão ativa no sistema")
    if st.button("🚪 Sair / Logout", use_container_width=True):
        st.session_state["autenticado"] = False
        st.session_state["usuario_logado"] = ""
        st.rerun()

# --- INICIALIZAÇÃO ---
try:
    aba_sheets = conectar_planilha()
    df_notas, cabecalho_planilha = carregar_dados(aba_sheets)
except Exception as e:
    st.error(f"Erro ao conectar ao Google Sheets: {e}")
    st.stop()

col_titulo, col_user_top = st.columns([4, 1])
with col_titulo:
    st.title("🧾 Gestão de Notas Fiscais e Impostos")
with col_user_top:
    st.write("")
    st.info(f"👤 **{usuario_atual}**")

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
        notas_ativas = df_notas[df_notas["Status"].astype(str).str.lower() != "cancelada"]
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

                ids_numericos = pd.to_numeric(df_notas["ID"], errors="coerce").dropna() if not df_notas.empty else pd.Series(dtype=float)
                novo_id = int(ids_numericos.max()) + 1 if not ids_numericos.empty else len(df_notas) + 1

                dados_novos = {
                    "ID": novo_id,
                    "Data_Emissao": data_emissao.strftime("%Y-%m-%d"),
                    "Numero_NF": numero_nf.strip(),
                    "Cliente": cliente.strip(),
                    "CNPJ_CPF": cnpj_cpf.strip(),
                    "Descricao": descricao.strip(),
                    "Valor_Bruto": valor_bruto_form,
                    "Reter_INSS": "Sim" if reter_inss_form else "Não",
                    "ISS": impostos["ISS"],
                    "IRRF": impostos["IRRF"],
                    "CSLL": impostos["CSLL"],
                    "INSS": impostos["INSS"],
                    "PIS": impostos["PIS"],
                    "COFINS": impostos["COFINS"],
                    "CBS_2027": impostos["CBS_2027"],
                    "Total_Impostos": impostos["Total_Impostos"],
                    "Valor_Liquido": impostos["Valor_Liquido"],
                    "Status": status_nf
                }

                # Respeita a ordem exata das colunas já existentes na sua planilha
                if cabecalho_planilha:
                    nova_linha = []
                    for col_orig in cabecalho_planilha:
                        norm = normalizar_texto(col_orig)
                        valor_celula = ""
                        for chave_padrao, val in dados_novos.items():
                            if norm == normalizar_texto(chave_padrao):
                                valor_celula = val
                                break
                        if valor_celula == "":
                            # Verifica apelidos comuns caso o cabeçalho original use outro nome
                            if norm in ["data", "emissao", "dt_emissao"]:
                                valor_celula = dados_novos["Data_Emissao"]
                            elif norm in ["numero", "nf", "nfe", "nota", "numero_nota"]:
                                valor_celula = dados_novos["Numero_NF"]
                            elif norm in ["tomador", "razao_social", "nome_cliente", "empresa"]:
                                valor_celula = dados_novos["Cliente"]
                            elif norm in ["cnpj", "cpf", "documento"]:
                                valor_celula = dados_novos["CNPJ_CPF"]
                            elif norm in ["servico", "historico", "discriminacao"]:
                                valor_celula = dados_novos["Descricao"]
                            elif norm in ["valor", "bruto", "valor_total", "valor_servico"]:
                                valor_celula = dados_novos["Valor_Bruto"]
                            elif norm in ["ir", "valor_ir", "valor_irrf"]:
                                valor_celula = dados_novos["IRRF"]
                            elif norm in ["cbs", "valor_cbs"]:
                                valor_celula = dados_novos["CBS_2027"]
                            elif norm in ["impostos", "total_retencoes", "retencoes"]:
                                valor_celula = dados_novos["Total_Impostos"]
                            elif norm in ["liquido", "valor_liq"]:
                                valor_celula = dados_novos["Valor_Liquido"]
                            elif norm in ["situacao", "estado"]:
                                valor_celula = dados_novos["Status"]
                        nova_linha.append(valor_celula)
                else:
                    nova_linha = [dados_novos[c] for c in COLUNAS_PADRAO]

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
        opcoes_status = df_notas["Status"].unique().tolist()
        filtro_status = st.multiselect(
            "Filtrar por Status",
            options=opcoes_status,
            default=opcoes_status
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
