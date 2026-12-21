import base64
from datetime import date, datetime, timedelta
import re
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
    "Latitude",
    "Longitude",
    "Raio Permitido (m)",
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


def extrair_coordenadas_texto(texto_coord):
    """Extrai (latitude, longitude) de texto como '-3.0354, -60.0189' ou link do Google Maps."""
    if not texto_coord or not str(texto_coord).strip():
        return None, None
    s = str(texto_coord).strip()
    padrao_url = re.search(r"@(-?\d+\.\d+),(-?\d+\.\d+)", s)
    if padrao_url:
        return padrao_url.group(1), padrao_url.group(2)
    padrao_q = re.search(r"[?&]q=(-?\d+\.\d+),(-?\d+\.\d+)", s)
    if padrao_q:
        return padrao_q.group(1), padrao_q.group(2)
    padrao_par = re.search(r"(-?\d{1,2}\.\d+)\s*[,;\s]\s*(-?\d{1,3}\.\d+)", s)
    if padrao_par:
        return padrao_par.group(1), padrao_par.group(2)
    return None, None

def buscar_dados_por_cep(cep_digitado):
    """Consulta endereço oficial via BrasilAPI v2 e geocodifica a rua exata via Photon/Nominatim."""
    cep_limpo = "".join(filter(str.isdigit, str(cep_digitado)))
    if len(cep_limpo) != 8:
        return None, "O CEP deve conter 8 dígitos."

    rua, bairro, cidade, uf = "", "", "", ""
    endereco_formatado = ""

    # 1. Consulta endereço oficial (BrasilAPI v2 -> fallback ViaCEP)
    try:
        url_b = "https://brasilapi.com.br" + "/api/cep/v2/" + cep_limpo
        resp_b = requests.get(url_b, timeout=10)
        if resp_b.status_code == 200:
            dados_b = resp_b.json()
            rua = str(dados_b.get("street") or "").strip()
            bairro = str(dados_b.get("neighborhood") or "").strip()
            cidade = str(dados_b.get("city") or "").strip()
            uf = str(dados_b.get("state") or "").strip()
    except Exception:
        pass

    if not cidade:
        try:
            url_v = "https://viacep.com.br" + "/ws/" + cep_limpo + "/json/"
            resp_v = requests.get(url_v, timeout=10)
            dados_v = resp_v.json()
            if not dados_v.get("erro"):
                rua = str(dados_v.get("logradouro") or "").strip()
                bairro = str(dados_v.get("bairro") or "").strip()
                cidade = str(dados_v.get("localidade") or "").strip()
                uf = str(dados_v.get("uf") or "").strip()
        except Exception:
            pass

    if not cidade:
        return None, "CEP não encontrado."

    partes = [p for p in [rua, bairro, f"{cidade}-{uf}"] if p]
    endereco_formatado = ", ".join(partes) + f" - CEP {cep_limpo[:5]}-{cep_limpo[5:]}"

    # 2. Geocodifica pela RUA exata (evitando centro genérico da cidade)
    lat_encontrada = ""
    lon_encontrada = ""
    headers = {"User-Agent": "ControleNotasFiscaisManaus/2.0"}

    consultas = []
    if rua and bairro:
        consultas.append(f"{rua}, {bairro}, {cidade}, {uf}, Brasil")
    if rua:
        consultas.append(f"{rua}, {cidade}, {uf}, Brasil")
    if bairro:
        consultas.append(f"{bairro}, {cidade}, {uf}, Brasil")

    # Tenta primeiro o Nominatim (OpenStreetMap) com rua + bairro
    url_nom = "https://nominatim." + "openstreetmap.org" + "/search"
    for q in consultas:
        try:
            r_nom = requests.get(
                url_nom,
                params={"q": q, "format": "json", "limit": 1, "countrycodes": "br"},
                headers=headers,
                timeout=10,
            )
            lista_nom = r_nom.json()
            if lista_nom:
                lat_encontrada = f"{float(lista_nom[0]['lat']):.6f}"
                lon_encontrada = f"{float(lista_nom[0]['lon']):.6f}"
                break
        except Exception:
            continue

    # Fallback: Photon (Komoot/OSM) caso o Nominatim não responda
    if not lat_encontrada and consultas:
        try:
            url_photon = "https://photon." + "komoot.io" + "/api/"
            r_ph = requests.get(
                url_photon,
                params={"q": consultas[0], "limit": 1},
                headers=headers,
                timeout=10,
            )
            feats = (r_ph.json() or {}).get("features") or []
            if feats:
                coords_ph = feats[0]["geometry"]["coordinates"]
                lon_encontrada = f"{float(coords_ph[0]):.6f}"
                lat_encontrada = f"{float(coords_ph[1]):.6f}"
        except Exception:
            pass

    return {
        "endereco": endereco_formatado,
        "lat": lat_encontrada,
        "lon": lon_encontrada,
    }, None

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

    # 1. Aba principal de Notas Fiscais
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

    # 2. Aba de Cadastro de Clientes (migra automaticamente para incluir Latitude, Longitude e Raio)
    try:
        aba_clientes = planilha.worksheet("Clientes")
    except gspread.exceptions.WorksheetNotFound:
        aba_clientes = planilha.add_worksheet(title="Clientes", rows=500, cols=12)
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
            if "Latitude" not in df_cli_antigo.columns:
                df_cli_antigo["Latitude"] = ""
            if "Longitude" not in df_cli_antigo.columns:
                df_cli_antigo["Longitude"] = ""
            if "Raio Permitido (m)" not in df_cli_antigo.columns:
                df_cli_antigo["Raio Permitido (m)"] = "250"
            else:
                df_cli_antigo["Raio Permitido (m)"] = df_cli_antigo[
                    "Raio Permitido (m)"
                ].replace("", "250")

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
    df["Raio Permitido (m)"] = df["Raio Permitido (m)"].replace("", "250")
    return df[COLUNAS_CLIENTES]


def salvar_clientes_completos(df):
    _, aba_clientes = conectar_planilha()
    aba_clientes.clear()
    dados_lista = [COLUNAS_CLIENTES] + df[COLUNAS_CLIENTES].values.tolist()
    aba_clientes.update(
        values=dados_lista, range_name="A1", value_input_option="RAW"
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
# ABA 1: CADASTRO, EDIÇÃO E EXCLUSÃO DE CLIENTES (COM GPS)
# ==========================================
with aba_clientes:
    st.subheader("Cadastrar Novo Cliente / Local de Serviço")
    st.caption(
        "Cadastre também a **Base / Escritório** nesta aba com as coordenadas GPS para habilitar o registro de ponto da equipe."
    )
    df_clientes = carregar_clientes()

    tipo_pessoa = st.radio(
        "Tipo de Cadastro:",
        options=["Pessoa Jurídica (CNPJ)", "Pessoa Física (CPF)", "Base / Escritório Interno"],
        horizontal=True,
        key="rad_novo_cli",
    )

    eh_pf = tipo_pessoa == "Pessoa Física (CPF)"
    eh_base = tipo_pessoa == "Base / Escritório Interno"

    if eh_base:
        label_nome = "Nome do Local *"
        placeholder_nome = "Ex: Base / Escritório"
        label_doc = "CNPJ (Opcional)"
        placeholder_doc = "00.000.000/0001-00"
        tipo_salvar = "Base / Escritório"
    elif eh_pf:
        label_nome = "Nome Completo *"
        placeholder_nome = "Ex: João da Silva"
        label_doc = "CPF *"
        placeholder_doc = "000.000.000-00"
        tipo_salvar = "Pessoa Física"
    else:
        label_nome = "Razão Social / Nome da Indústria *"
        placeholder_nome = "Ex: Astemo - Av. Torquato Tapajós"
        label_doc = "CNPJ *"
        placeholder_doc = "00.000.000/0001-00"
        tipo_salvar = "Pessoa Jurídica"

    for chave_st in ["cad_cep_endereco", "cad_cep_lat", "cad_cep_lon"]:
        if chave_st not in st.session_state:
            st.session_state[chave_st] = ""

    st.markdown("**Busca Rápida por CEP (Preenche Endereço e Coordenadas)**")
    c_cep1, c_cep2, c_cep3 = st.columns([2, 1, 2])
    with c_cep1:
        cep_busca_novo = st.text_input(
            "CEP (Opcional)",
            placeholder="Ex: 69077-000",
            key="input_cep_novo_cli",
        )
    with c_cep2:
        st.write("")
        st.write("")
        btn_buscar_cep_novo = st.button("Buscar CEP", key="btn_cep_novo_cli")
    with c_cep3:
        st.write("")
        if btn_buscar_cep_novo:
            res_cep, erro_cep = buscar_dados_por_cep(cep_busca_novo)
            if erro_cep:
                st.error(erro_cep)
            else:
                st.session_state["cad_cep_endereco"] = res_cep["endereco"]
                st.session_state["cad_cep_lat"] = res_cep["lat"]
                st.session_state["cad_cep_lon"] = res_cep["lon"]
                if res_cep["lat"]:
                    st.success("Endereço e coordenadas preenchidos!")
                else:
                    st.warning("Endereço encontrado, mas ajuste o GPS manualmente se necessário.")

    with st.form("form_cadastro_cliente", clear_on_submit=True):
        col_c1, col_c2 = st.columns(2)
        with col_c1:
            novo_nome_cliente = st.text_input(
                label_nome,
                placeholder=placeholder_nome,
            )
            novo_contato_cliente = st.text_input(
                "Contato / E-mail / Endereço (Opcional)",
                value = st.session_state["cad_cep_endereco"],
                placeholder="Ex: Av. Torquato Tapajós, Manaus-AM",
            )
        with col_c2:
            novo_doc_cliente = st.text_input(
                label_doc, placeholder = placeholder_doc
            )
            novo_raio = st.number_input(
                "Raio Permitido para Ponto GPS (metros) *",
                min_value = 50,
                max_value = 2000,
                value = 250,
                step = 50,
            )

        st.markdown("**Localização GPS do Cliente / Local (Obrigatória para Controle de Ponto)**")
        cg1, cg2, cg3 = st.columns([2, 1, 1])
        with cg1:
            colar_maps = st.text_input(
                "Colar Coordenadas ou Link do Google Maps (Atalho)",
                placeholder="Ex: -3.035412, -60.018945",
            )
        with cg2:
            nova_lat = st.text_input(
                "Latitude *",
                value = st.session_state["cad_cep_lat"],
                placeholder="Ex: -3.035412"
            )
        with cg3:
            nova_lon = st.text_input(
                "Longitude *",
                value = st.session_state["cad_cep_lon"],
                placeholder = "Ex: -60.018945"
            )

        btn_salvar_cliente = st.form_submit_button(
            "Salvar Cliente / Local", type="primary"
        )

        if btn_salvar_cliente:
            nome_limpo = novo_nome_cliente.strip()
            doc_limpo = novo_doc_cliente.strip()
            doc_numeros = "".join(filter(str.isdigit, doc_limpo))

            lat_final = nova_lat.strip().replace(",", ".")
            lon_final = nova_lon.strip().replace(",", ".")
            if colar_maps.strip():
                lat_ext, lon_ext = extrair_coordenadas_texto(colar_maps)
                if lat_ext and lon_ext:
                    lat_final = lat_ext
                    lon_final = lon_ext

            coord_valida = False
            try:
                if lat_final and lon_final:
                    lat_f = float(lat_final)
                    lon_f = float(lon_final)
                    if -90 <= lat_f <= 90 and -180 <= lon_f <= 180:
                        coord_valida = True
                        lat_final = f"{lat_f:.6f}"
                        lon_final = f"{lon_f:.6f}"
            except ValueError:
                coord_valida = False

            if not nome_limpo:
                st.error(f"Preencha o campo {label_nome.replace(' *', '')}.")
            elif not eh_base and not doc_limpo:
                st.error(f"Preencha o {label_doc.replace(' *', '')}.")
            elif eh_pf and len(doc_numeros) != 11:
                st.error("O CPF deve conter exatamente 11 dígitos.")
            elif not eh_pf and not eh_base and len(doc_numeros) != 14:
                st.error("O CNPJ deve conter exatamente 14 dígitos.")
            elif not coord_valida:
                st.error(
                    "Informe coordenadas GPS válidas (Latitude e Longitude, ex.: -3.035412 e -60.018945)."
                )
            else:
                nomes_existentes = (
                    df_clientes["Nome Cliente"].str.strip().str.lower().tolist()
                )
                docs_existentes = [
                    d
                    for d in df_clientes["CPF/CNPJ"]
                    .str.replace(r"\D", "", regex=True)
                    .tolist()
                    if d
                ]

                if nome_limpo.lower() in nomes_existentes:
                    st.warning(
                        f"O cliente/local '{nome_limpo}' já está cadastrado na base."
                    )
                elif doc_numeros and doc_numeros in docs_existentes:
                    st.warning(
                        f"Já existe um cadastro com o documento '{doc_limpo}'."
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
                            lat_final,
                            lon_final,
                            str(int(novo_raio)),
                        ]
                        aba_cli_sheet.append_row(
                            nova_linha_cli, value_input_option = "RAW"
                        )
                        st.success(
                            f"'{nome_limpo}' cadastrado com GPS ({lat_final}, {lon_final}) e raio de {int(novo_raio)} m!"
                        )
                        st.session_state["cad_cep_endereco"] = ""
                        st.session_state["cad_cep_lat"] = ""
                        st.session_state["cad_cep_lon"] = ""
                        st.rerun()
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao cadastrar cliente: {e}")

    st.divider()
    st.subheader("Clientes e Locais Cadastrados")

    if df_clientes.empty:
        st.info("Nenhum cliente cadastrado ainda.")
    else:
        sem_gps = df_clientes[
            (df_clientes["Latitude"].str.strip() == "")
            | (df_clientes["Longitude"].str.strip() == "")
        ]
        if not sem_gps.empty:
            st.warning(
                f"Atenção: {len(sem_gps)} cliente(s) cadastrado(s) ainda estão sem coordenadas GPS ({', '.join(sem_gps['Nome Cliente'].tolist())}). Edite abaixo para liberar o registro de ponto nesses locais."
            )

        busca_cli = st.text_input("Buscar cliente por nome ou CPF/CNPJ:")
        if busca_cli:
            mask_cli = df_clientes.apply(
                lambda r: busca_cli.lower() in str(r).lower(), axis=1
            )
            df_cli_exibir = df_clientes[mask_cli]
        else:
            df_cli_exibir = df_clientes

        st.dataframe(
            df_cli_exibir[
                [
                    "Tipo",
                    "Nome Cliente",
                    "CPF/CNPJ",
                    "Latitude",
                    "Longitude",
                    "Raio Permitido (m)",
                    "Contato / Observação",
                ]
            ],
            use_container_width=True,
            hide_index=True,
        )

        # --- EDITAR CLIENTE CADASTRADO ---
        with st.expander("Editar Dados e Coordenadas GPS de um Cliente", expanded=False):
            opcoes_cli_edit = {
                f"{r['Nome Cliente']} ({r['CPF/CNPJ'] or r['Tipo']})": r["ID Cliente"]
                for _, r in df_clientes.sort_values(by="Nome Cliente").iterrows()
            }
            cli_edit_sel = st.selectbox(
                "Selecione o cliente/local para editar:",
                list(opcoes_cli_edit.keys()),
                key="sel_cli_editar",
            )
            id_cli_edit = opcoes_cli_edit[cli_edit_sel]
            idx_cli = df_clientes[df_clientes["ID Cliente"] == id_cli_edit].index[0]
            reg_cli = df_clientes.loc[idx_cli]

            opcoes_tipo_edit = [
                "Pessoa Jurídica (CNPJ)",
                "Pessoa Física (CPF)",
                "Base / Escritório Interno",
            ]
            if reg_cli["Tipo"] == "Pessoa Física":
                idx_tipo_atual = 1
            elif reg_cli["Tipo"] == "Base / Escritório":
                idx_tipo_atual = 2
            else:
                idx_tipo_atual = 0

            edit_tipo_radio = st.radio(
                "Tipo de Cadastro:",
                options=opcoes_tipo_edit,
                index=idx_tipo_atual,
                horizontal=True,
                key=f"rad_edit_cli_{id_cli_edit}",
            )
            edit_eh_pf = edit_tipo_radio == "Pessoa Física (CPF)"
            edit_eh_base = edit_tipo_radio == "Base / Escritório Interno"

            if edit_eh_base:
                edit_label_nome = "Nome do Local *"
                edit_label_doc = "CNPJ (Opcional)"
                edit_tipo_final = "Base / Escritório"
            elif edit_eh_pf:
                edit_label_nome = "Nome Completo *"
                edit_label_doc = "CPF *"
                edit_tipo_final = "Pessoa Física"
            else:
                edit_label_nome = "Razão Social / Nome da Indústria *"
                edit_label_doc = "CNPJ *"
                edit_tipo_final = "Pessoa Jurídica"

            try:
                raio_atual_int = int(float(reg_cli.get("Raio Permitido (m)", "250") or "250"))
            except ValueError:
                raio_atual_int = 250

            chave_ed_end = f"ed_cep_end_{id_cli_edit}"
            chave_ed_lat = f"ed_cep_lat_{id_cli_edit}"
            chave_ed_lon = f"ed_cep_lon_{id_cli_edit}"

            if chave_ed_end not in st.session_state:
                st.session_state[chave_ed_end] = reg_cli["Contato / Observação"]
            if chave_ed_lat not in st.session_state:
                st.session_state[chave_ed_lat] = str(reg_cli.get("Latitude", ""))
            if chave_ed_lon not in st.session_state:
                st.session_state[chave_ed_lon] = str(reg_cli.get("Longitude", ""))

            st.markdown("**Atualizar Endereço e Coordenadas por CEP**")
            ec_cep1, ec_cep2, ec_cep3 = st.columns([2, 1, 2])
            with ec_cep1:
                cep_busca_ed = st.text_input(
                    "CEP (Opcional)",
                    placeholder="Ex: 69077-000",
                    key=f"input_cep_ed_{id_cli_edit}",
                )
            with ec_cep2:
                st.write("")
                st.write("")
                btn_buscar_cep_ed = st.button(
                    "Buscar CEP", key=f"btn_cep_ed_{id_cli_edit}"
                )
            with ec_cep3:
                st.write("")
                if btn_buscar_cep_ed:
                    res_cep_ed, erro_cep_ed = buscar_dados_por_cep(cep_busca_ed)
                    if erro_cep_ed:
                        st.error(erro_cep_ed)
                    else:
                        st.session_state[chave_ed_end] = res_cep_ed["endereco"]
                        st.session_state[chave_ed_lat] = res_cep_ed["lat"]
                        st.session_state[chave_ed_lon] = res_cep_ed["lon"]
                        if res_cep_ed["lat"]:
                            st.success("Endereço e coordenadas atualizados!")
                        else:
                            st.warning("Endereço encontrado. Ajuste o GPS manualmente.")

            with st.form(f"form_editar_cliente_{id_cli_edit}"):
                ec1, ec2 = st.columns(2)
                with ec1:
                    edit_cli_nome = st.text_input(
                        edit_label_nome, value=reg_cli["Nome Cliente"]
                    )
                    edit_cli_contato = st.text_input(
                        "Contato / E-mail / Endereço",
                        value = st.session_state[chave_ed_end],
                    )
                with ec2:
                    edit_cli_doc = st.text_input(
                        edit_label_doc, value=reg_cli["CPF/CNPJ"]
                    )
                    edit_cli_raio = st.number_input(
                        "Raio Permitido para Ponto GPS (metros) *",
                        min_value=50,
                        max_value=2000,
                        value=raio_atual_int,
                        step=50,
                    )

                eg1, eg2, eg3 = st.columns([2, 1, 1])
                with eg1:
                    edit_colar_maps = st.text_input(
                        "Colar Coordenadas ou Link do Google Maps (Atalho)",
                        placeholder="Ex: -3.035412, -60.018945",
                    )
                with eg2:
                    edit_cli_lat = st.text_input(
                        "Latitude *", value=st.session_state[chave_ed_lat]
                    )
                with eg3:
                    edit_cli_lon = st.text_input(
                        "Longitude *", value=st.session_state[chave_ed_lon]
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

                    lat_ed = edit_cli_lat.strip().replace(",", ".")
                    lon_ed = edit_cli_lon.strip().replace(",", ".")
                    if edit_colar_maps.strip():
                        lat_ext, lon_ext = extrair_coordenadas_texto(edit_colar_maps)
                        if lat_ext and lon_ext:
                            lat_ed = lat_ext
                            lon_ed = lon_ext

                    coord_ed_ok = False
                    try:
                        if lat_ed and lon_ed:
                            lf = float(lat_ed)
                            lof = float(lon_ed)
                            if -90 <= lf <= 90 and -180 <= lof <= 180:
                                coord_ed_ok = True
                                lat_ed = f"{lf:.6f}"
                                lon_ed = f"{lof:.6f}"
                    except ValueError:
                        coord_ed_ok = False

                    if not nome_novo_limpo:
                        st.error("Preencha o Nome/Razão Social.")
                    elif not edit_eh_base and not doc_novo_limpo:
                        st.error("Preencha o CPF/CNPJ.")
                    elif edit_eh_pf and len(doc_novo_nums) != 11:
                        st.error("O CPF deve conter exatamente 11 dígitos.")
                    elif not edit_eh_pf and not edit_eh_base and len(doc_novo_nums) != 14:
                        st.error("O CNPJ deve conter exatamente 14 dígitos.")
                    elif not coord_ed_ok:
                        st.error("Informe coordenadas GPS válidas (Latitude e Longitude).")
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
                        docs_outros = [
                            d
                            for d in outros_clientes["CPF/CNPJ"]
                            .str.replace(r"\D", "", regex=True)
                            .tolist()
                            if d
                        ]

                        if nome_novo_limpo.lower() in nomes_outros:
                            st.warning(
                                f"Já existe outro cadastro com o nome '{nome_novo_limpo}'."
                            )
                        elif doc_novo_nums and doc_novo_nums in docs_outros:
                            st.warning(
                                f"Já existe outro cadastro com o documento '{doc_novo_limpo}'."
                            )
                        else:
                            try:
                                nome_antigo = reg_cli["Nome Cliente"]
                                df_clientes.loc[idx_cli, "Tipo"] = edit_tipo_final
                                df_clientes.loc[idx_cli, "Nome Cliente"] = nome_novo_limpo
                                df_clientes.loc[idx_cli, "CPF/CNPJ"] = doc_novo_limpo
                                df_clientes.loc[idx_cli, "Contato / Observação"] = (
                                    edit_cli_contato.strip()
                                )
                                df_clientes.loc[idx_cli, "Latitude"] = lat_ed
                                df_clientes.loc[idx_cli, "Longitude"] = lon_ed
                                df_clientes.loc[idx_cli, "Raio Permitido (m)"] = str(
                                    int(edit_cli_raio)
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

                                st.success("Dados e coordenadas atualizados com sucesso!")
                                del st.session_state[chave_ed_end]
                                del st.session_state[chave_ed_lat]
                                del st.session_state[chave_ed_lon]
                                st.rerun()
                                st.rerun()
                            except Exception as e:
                                st.error(f"Erro ao atualizar cliente: {e}")

        # --- EXCLUIR CLIENTE ---
        with st.expander("Excluir um Cliente Cadastrado", expanded=False):
            opcoes_cli_del = {
                f"{r['Nome Cliente']} ({r['CPF/CNPJ'] or r['Tipo']})": r["ID Cliente"]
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
                placeholder="Ex: Manutenção Elétrica / Inspeção SPDA",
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
    st.subheader("Consulta de Notas Fiscais por Competência e Situação")
    df_notas = carregar_notas()

    if df_notas.empty:
        st.info("Nenhuma nota fiscal cadastrada ainda.")
    else:
        df_proc = preparar_dataframe_com_competencia(df_notas)

        f1, f2, f3, f4 = st.columns(4)
        anos_disp = sorted([a for a in df_proc["Ano"].unique() if a > 0], reverse=True)
        opcoes_ano = ["Todos"] + [str(a) for a in anos_disp]
        ano_sel = f1.selectbox("Ano:", opcoes_ano, key="cons_ano")
        mes_sel = f2.selectbox(
            "Mês:", ["Todos"] + list(NOMES_MESES.values()), key="cons_mes"
        )
        status_sel = f3.selectbox(
            "Status Pagamento:",
            ["Todos", "Em aberto", "Pago", "Cancelado"],
            key="cons_status",
        )
        busca_texto = f4.text_input("Buscar (Cliente, NF, Pedido):")

        df_filt = df_proc.copy()
        if ano_sel != "Todos":
            df_filt = df_filt[df_filt["Ano"] == int(ano_sel)]
        if mes_sel != "Todos":
            df_filt = df_filt[df_filt["Mês"] == mes_sel]
        if status_sel != "Todos":
            df_filt = df_filt[df_filt["Status Pagamento"] == status_sel]
        if busca_texto.strip():
            termo = busca_texto.strip().lower()
            df_filt = df_filt[
                df_filt.apply(lambda r: termo in str(r).lower(), axis=1)
            ]

        ativas = df_filt[df_filt["Status Pagamento"] != "Cancelado"]
        tot_bruto = ativas["Valor Bruto Num"].sum()
        tot_liq = ativas["Valor Líquido Num"].sum()
        tot_pago = ativas[ativas["Status Pagamento"] == "Pago"][
            "Valor Líquido Num"
        ].sum()
        tot_aberto = ativas[ativas["Status Pagamento"] == "Em aberto"][
            "Valor Líquido Num"
        ].sum()

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Qtd. Notas Ativas", len(ativas))
        m2.metric("Total Bruto", f"R$ {tot_bruto:,.2f}")
        m3.metric("Total Líquido Recebido", f"R$ {tot_pago:,.2f}")
        m4.metric("Total Líquido Em Aberto", f"R$ {tot_aberto:,.2f}")

        cols_exibir = [
            "Número NF",
            "Data Emissão",
            "Data Vencimento",
            "Situação",
            "Data Pagamento",
            "Cliente",
            "Serviço",
            "Pedido de Compra",
            "Valor Bruto (R$)",
            "Valor Líquido (R$)",
            "Link PDF",
        ]
        st.dataframe(
            df_filt[cols_exibir],
            use_container_width=True,
            hide_index=True,
            column_config={
                "Link PDF": st.column_config.LinkColumn(
                    "PDF", display_text="Abrir PDF"
                )
            },
        )

        csv_bytes = (
            df_filt[cols_exibir].to_csv(index=False, sep=";").encode("utf-8-sig")
        )
        st.download_button(
            "Exportar Consulta para Excel (CSV)",
            data=csv_bytes,
            file_name="notas_fiscais_filtradas.csv",
            mime="text/csv",
        )


# ==========================================
# ABA 4: CÁLCULO DE IMPOSTOS (INCLUINDO CALCULADORA DA ANA)
# ==========================================
with aba_impostos:
    st.subheader("Calculadora Rápida para Emissão de Nota (Portal do Governo)")
    st.caption(
        "Digite o valor bruto do serviço para obter os valores exatos de retenção e tributos com cópia em 1 clique."
    )

    col_val, col_ano, col_inss = st.columns([2, 1, 1])

    with col_val:
        valor_simulacao = st.number_input(
            "Valor Bruto do Serviço (R$)",
            min_value=0.0,
            step=100.0,
            format="%.2f",
            key="calc_rapida_ana",
        )

    with col_ano:
        ano_emissao_sim = st.selectbox(
            "Ano de Referência",
            options=[2026, 2027],
            index=0,
            key="ano_calc_ana",
        )

    with col_inss:
        st.write("")
        st.write("")
        reter_inss_sim = st.checkbox(
            "Reter INSS (11%)", value=False, key="inss_calc_ana"
        )

    if valor_simulacao > 0:
        iss_s = valor_simulacao * 0.05
        ir_s = valor_simulacao * 0.015
        csll_s = valor_simulacao * 0.01
        inss_s = valor_simulacao * 0.11 if reter_inss_sim else 0.0

        if ano_emissao_sim >= 2027:
            pis_s = 0.0
            cofins_s = 0.0
            cbs_s = valor_simulacao * 0.1045
        else:
            pis_s = valor_simulacao * 0.0065
            cofins_s = valor_simulacao * 0.03
            cbs_s = 0.0

        total_imp_s = iss_s + ir_s + csll_s + inss_s + pis_s + cofins_s + cbs_s
        valor_liq_s = valor_simulacao - total_imp_s

        def fmt_br(v):
            return f"{v:.2f}".replace(".", ",")

        c1, c2, c3, c4 = st.columns(4)
        with c1:
            st.markdown("**ISS (5%)**")
            st.code(fmt_br(iss_s), language=None)
        with c2:
            st.markdown("**IRRF (1,5%)**")
            st.code(fmt_br(ir_s), language=None)
        with c3:
            st.markdown("**CSLL (1%)**")
            st.code(fmt_br(csll_s), language=None)
        with c4:
            st.markdown("**INSS (11%)**")
            st.code(fmt_br(inss_s), language=None)

        if ano_emissao_sim >= 2027:
            c5, c6, c7 = st.columns([1, 1, 2])
            with c5:
                st.markdown("**CBS 2027 (10,45%)**")
                st.code(fmt_br(cbs_s), language=None)
            with c6:
                st.markdown("**Total Impostos**")
                st.code(fmt_br(total_imp_s), language=None)
            with c7:
                st.metric(
                    "Valor Líquido da Nota",
                    f"R$ {valor_liq_s:,.2f}".replace(",", "X")
                    .replace(".", ",")
                    .replace("X", "."),
                )
        else:
            c5, c6, c7, c8 = st.columns(4)
            with c5:
                st.markdown("**PIS (0,65%)**")
                st.code(fmt_br(pis_s), language=None)
            with c6:
                st.markdown("**COFINS (3%)**")
                st.code(fmt_br(cofins_s), language=None)
            with c7:
                st.markdown("**Total Impostos**")
                st.code(fmt_br(total_imp_s), language=None)
            with c8:
                st.metric(
                    "Valor Líquido",
                    f"R$ {valor_liq_s:,.2f}".replace(",", "X")
                    .replace(".", ",")
                    .replace("X", "."),
                )

    st.divider()
    st.subheader("Apuração de Impostos sobre Notas Emitidas no Período")
    df_imp = carregar_notas()
    if df_imp.empty:
        st.info("Nenhuma nota cadastrada para apuração.")
    else:
        df_imp_p = preparar_dataframe_com_competencia(df_imp)
        df_imp_p = df_imp_p[df_imp_p["Status Pagamento"] != "Cancelado"]

        ci1, ci2 = st.columns(2)
        anos_i = sorted([a for a in df_imp_p["Ano"].unique() if a > 0], reverse=True)
        ano_i_sel = ci1.selectbox(
            "Ano de Competência:",
            ["Todos"] + [str(a) for a in anos_i],
            key="imp_ano",
        )
        mes_i_sel = ci2.selectbox(
            "Mês de Competência:",
            ["Todos"] + list(NOMES_MESES.values()),
            key="imp_mes",
        )

        if ano_i_sel != "Todos":
            df_imp_p = df_imp_p[df_imp_p["Ano"] == int(ano_i_sel)]
        if mes_i_sel != "Todos":
            df_imp_p = df_imp_p[df_imp_p["Mês"] == mes_i_sel]

        base_bruta = df_imp_p["Valor Bruto Num"].sum()
        retido_efetivo = base_bruta - df_imp_p["Valor Líquido Num"].sum()

        im1, im2, im3, im4 = st.columns(4)
        im1.metric("Faturamento Bruto", f"R$ {base_bruta:,.2f}")
        im2.metric("ISS Estimado (5%)", f"R$ {base_bruta * 0.05:,.2f}")
        im3.metric(
            "Federais (IR+CSLL+PIS+COFINS 6,15%)",
            f"R$ {base_bruta * 0.0615:,.2f}",
        )
        im4.metric("Diferença Bruto - Líquido", f"R$ {retido_efetivo:,.2f}")


# ==========================================
# ABA 5: EDITAR OU EXCLUIR NOTAS FISCAIS
# ==========================================
with aba_edicao:
    st.subheader("Editar ou Excluir Nota Fiscal")
    df_ed = carregar_notas()

    if df_ed.empty:
        st.info("Nenhuma nota fiscal cadastrada.")
    else:
        opcoes_nf = {
            f"NF {r['Número NF']} | {r['Data Emissão']} | {r['Cliente']} | R$ {r['Valor Líquido (R$)']} ({r['Status Pagamento']})": r[
                "ID"
            ]
            for _, r in df_ed.iterrows()
        }
        nf_sel_label = st.selectbox(
            "Selecione a Nota Fiscal:", options=list(opcoes_nf.keys())
        )
        id_nf_sel = opcoes_nf[nf_sel_label]
        idx_nf = df_ed[df_ed["ID"] == id_nf_sel].index[0]
        reg_nf = df_ed.loc[idx_nf]

        with st.form(f"form_editar_nf_{id_nf_sel}"):
            e1, e2, e3 = st.columns(3)
            with e1:
                ed_num = st.text_input("Número NF:", value=reg_nf["Número NF"])
                ed_ped = st.text_input(
                    "Pedido de Compra:", value=reg_nf["Pedido de Compra"]
                )
                status_opts = ["Em aberto", "Pago", "Cancelado"]
                idx_st = (
                    status_opts.index(reg_nf["Status Pagamento"])
                    if reg_nf["Status Pagamento"] in status_opts
                    else 0
                )
                ed_status = st.selectbox(
                    "Status Pagamento:", options=status_opts, index=idx_st
                )
            with e2:
                try:
                    dt_em_obj = datetime.strptime(
                        reg_nf["Data Emissão"], "%d/%m/%Y"
                    ).date()
                except ValueError:
                    dt_em_obj = date.today()
                ed_emissao = st.date_input(
                    "Data Emissão:", value=dt_em_obj, format="DD/MM/YYYY"
                )
                ed_bruto = st.number_input(
                    "Valor Bruto (R$):",
                    min_value=0.0,
                    value=float(
                        str(reg_nf["Valor Bruto (R$)"] or "0").replace(",", ".")
                    ),
                    format="%.2f",
                )
                ed_liquido = st.number_input(
                    "Valor Líquido (R$):",
                    min_value=0.0,
                    value=float(
                        str(reg_nf["Valor Líquido (R$)"] or "0").replace(",", ".")
                    ),
                    format="%.2f",
                )
            with e3:
                try:
                    dt_vc_obj = datetime.strptime(
                        reg_nf["Data Vencimento"], "%d/%m/%Y"
                    ).date()
                except ValueError:
                    dt_vc_obj = date.today()
                ed_venc = st.date_input(
                    "Data Vencimento:", value=dt_vc_obj, format="DD/MM/YYYY"
                )
                try:
                    dt_pg_obj = (
                        datetime.strptime(
                            reg_nf["Data Pagamento"], "%d/%m/%Y"
                        ).date()
                        if reg_nf["Data Pagamento"].strip()
                        else None
                    )
                except ValueError:
                    dt_pg_obj = None
                ed_pgto = st.date_input(
                    "Data Pagamento:", value=dt_pg_obj, format="DD/MM/YYYY"
                )
                ed_serv = st.text_input("Serviço:", value=reg_nf["Serviço"])

            if st.form_submit_button("Salvar Alterações da Nota", type="primary"):
                df_ed.loc[idx_nf, "Número NF"] = ed_num.strip()
                df_ed.loc[idx_nf, "Pedido de Compra"] = ed_ped.strip()
                df_ed.loc[idx_nf, "Status Pagamento"] = ed_status
                df_ed.loc[idx_nf, "Data Emissão"] = ed_emissao.strftime("%d/%m/%Y")
                df_ed.loc[idx_nf, "Data Vencimento"] = ed_venc.strftime("%d/%m/%Y")
                df_ed.loc[idx_nf, "Data Pagamento"] = (
                    ed_pgto.strftime("%d/%m/%Y") if ed_pgto else ""
                )
                df_ed.loc[idx_nf, "Valor Bruto (R$)"] = f"{ed_bruto:.2f}"
                df_ed.loc[idx_nf, "Valor Líquido (R$)"] = f"{ed_liquido:.2f}"
                df_ed.loc[idx_nf, "Serviço"] = ed_serv.strip()

                salvar_notas_completas(df_ed)
                st.success("Nota fiscal atualizada com sucesso!")
                st.rerun()

        st.divider()
        conf_del_nf = st.checkbox("Confirmo a exclusão permanente desta Nota Fiscal.")
        if st.button("Excluir Nota Fiscal"):
            if conf_del_nf:
                df_ed = df_ed.drop(index=idx_nf).reset_index(drop=True)
                salvar_notas_completas(df_ed)
                st.success("Nota fiscal excluída com sucesso!")
                st.rerun()
            else:
                st.warning("Marque a confirmação antes de excluir.")
