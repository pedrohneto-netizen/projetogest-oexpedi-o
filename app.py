import io
import re
import zipfile
import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st

# =========================================================
# 1. CONFIGURAÇÃO E METAS (SLA TARGETS)
# =========================================================
st.set_page_config(
    page_title="SPX DockLog + QueueList | Neon Dark",
    page_icon="🔥",
    layout="wide",
    initial_sidebar_state="expanded",
)

NEON_ORANGE = "#FF5A00"
NEON_GLOW = "#FF8533"
BG_DARK = "#0B0D10"
CARD_DARK = "#14181F"
BORDER_DARK = "#262D38"
OK_GREEN = "#00E676"
ALERT_RED = "#FF3D57"
CYAN_ACCENT = "#00D4FF"
AMBER_WARN = "#FFB300"

SLA_IDLE_MAX = 3.0       # Bancadas vazias: <= 3 min
SLA_OCC_MAX = 10.0       # Bancadas ocupadas: <= 10 min
SLA_WAIT_MAX = 40.0      # Espera do motorista: <= 40 min

STATUS_MAP = {
    "pending": "Pendente (Devolução)",
    "pendente": "Pendente (Devolução)",
    "return": "Pendente (Devolução)",
    "assigned": "Atribuído (Mesa/Carregando)",
    "atribuido": "Atribuído (Mesa/Carregando)",
    "atribuído": "Atribuído (Mesa/Carregando)",
    "occupied": "Atribuído (Mesa/Carregando)",
    "waiting": "Em Espera (Análise Analista)",
    "em espera": "Em Espera (Análise Analista)",
    "onhold": "Em Espera (Análise Analista)",
    "on hold": "Em Espera (Análise Analista)",
    "ended": "Concluído / Finalizado",
    "completed": "Concluído / Finalizado",
    "finished": "Concluído / Finalizado",
    "concluido": "Concluído / Finalizado",
    "concluído": "Concluído / Finalizado",
    "finalizado": "Concluído / Finalizado",
}

st.markdown(
    f"""
    <style>
        .stApp {{
            background: radial-gradient(circle at top right, rgba(255, 90, 0, 0.12), transparent 35%), {BG_DARK};
            color: #F3F5F8;
            font-family: 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
        }}
        .neon-header {{
            background: linear-gradient(120deg, #12151B 0%, #1D1410 55%, #2B1408 100%);
            border: 1px solid {NEON_ORANGE};
            box-shadow: 0 0 22px rgba(255, 90, 0, 0.30);
            padding: 20px 26px;
            border-radius: 14px;
            margin-bottom: 18px;
        }}
        .neon-header h1 {{
            margin: 0;
            font-size: 25px;
            font-weight: 800;
            color: #FFFFFF;
            text-shadow: 0 0 12px rgba(255, 90, 0, 0.65);
        }}
        .neon-header p {{
            margin: 5px 0 0 0;
            font-size: 13.5px;
            color: #D8DEE9;
        }}
        .kpi-card {{
            background: {CARD_DARK};
            border: 1px solid {BORDER_DARK};
            border-top: 3px solid {NEON_ORANGE};
            border-radius: 12px;
            padding: 14px 16px;
            box-shadow: 0 6px 18px rgba(0, 0, 0, 0.35);
            margin-bottom: 10px;
        }}
        .kpi-card.ok {{ border-top-color: {OK_GREEN}; }}
        .kpi-card.alert {{ border-top-color: {ALERT_RED}; }}
        .kpi-label {{
            font-size: 11px;
            font-weight: 700;
            color: #9AA5B4;
            text-transform: uppercase;
            letter-spacing: 0.6px;
        }}
        .kpi-value {{
            font-size: 25px;
            font-weight: 800;
            color: #FFFFFF;
            margin-top: 4px;
        }}
        .kpi-sub {{
            font-size: 12px;
            color: #B8C2CC;
            margin-top: 2px;
        }}
        .insight-pos {{
            background: rgba(0, 230, 118, 0.08);
            border: 1px solid rgba(0, 230, 118, 0.35);
            border-left: 5px solid {OK_GREEN};
            padding: 12px 15px;
            border-radius: 10px;
            margin-bottom: 10px;
            color: #D9FFE8;
            font-size: 14px;
        }}
        .insight-neg {{
            background: rgba(255, 90, 0, 0.10);
            border: 1px solid rgba(255, 61, 87, 0.45);
            border-left: 5px solid {ALERT_RED};
            padding: 12px 15px;
            border-radius: 10px;
            margin-bottom: 10px;
            color: #FFD8DC;
            font-size: 14px;
        }}
        div[data-testid="stSidebar"] {{
            background-color: #101318;
            border-right: 1px solid {BORDER_DARK};
        }}
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    """
    <div class="neon-header">
        <h1>🔥 SPX DockLog + QueueList — Controle Neon por Placa</h1>
        <p>Apenas mesas <b>abertas e ativas</b> • Placas <b>deduplicadas</b> entre bases • Metas: <b>≤ 3m vazia</b> • <b>≤ 10m ocupada</b> • <b>≤ 40m espera</b></p>
    </div>
    """,
    unsafe_allow_html=True,
)


# =========================================================
# 2. NORMALIZAÇÃO E LEITURA
# =========================================================
def normalize_plate(value) -> str | None:
    if pd.isna(value):
        return None
    cleaned = re.sub(r"[^A-Z0-9]", "", str(value).upper().strip())
    return cleaned or None


def normalize_queue_status(value) -> str:
    if pd.isna(value):
        return "Desconhecido"
    key = str(value).strip().lower()
    return STATUS_MAP.get(key, str(value).strip())


def read_csv_bytes(content: bytes) -> pd.DataFrame | None:
    for enc in ("utf-8-sig", "utf-8", "latin1"):
        try:
            df = pd.read_csv(io.BytesIO(content), encoding=enc, low_memory=False)
            if not df.empty:
                return df
        except Exception:
            continue
    return None


@st.cache_data(show_spinner="Consolidando ZIP de CSVs do DockLog...")
def load_docklog_zip(files_payload: list[tuple[str, bytes]]) -> pd.DataFrame:
    frames = []
    for fname, raw_bytes in files_payload:
        lower = fname.lower()
        if lower.endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                members = sorted(
                    [
                        m
                        for m in zf.namelist()
                        if not m.endswith("/")
                        and m.lower().endswith(".csv")
                        and not m.startswith("__MACOSX")
                    ]
                )
                for member in members:
                    sub = read_csv_bytes(zf.read(member))
                    if sub is not None and not sub.empty:
                        sub["_source_file"] = member
                        frames.append(sub)
        elif lower.endswith(".csv"):
            sub = read_csv_bytes(raw_bytes)
            if sub is not None and not sub.empty:
                sub["_source_file"] = fname
                frames.append(sub)

    if not frames:
        return pd.DataFrame()

    df = pd.concat(frames, ignore_index=True)
    df.columns = [str(c).strip() for c in df.columns]
    dedup_cols = [c for c in df.columns if c != "_source_file"]
    df = df.drop_duplicates(subset=dedup_cols).reset_index(drop=True)

    df["dt"] = pd.to_datetime(df["Update Time"], errors="coerce")
    df = df.dropna(subset=["dt"]).copy()
    df["orig_idx"] = np.arange(len(df))
    df = df.sort_values(["dt", "orig_idx"], ascending=[True, False]).reset_index(drop=True)

    df["Date"] = df["dt"].dt.date
    df["Hour"] = df["dt"].dt.hour

    assigned_plate = (
        df["Assigned Vehicle Number"].apply(normalize_plate)
        if "Assigned Vehicle Number" in df.columns
        else pd.Series(None, index=df.index)
    )
    occupied_plate = (
        df["Occupied Vehicle Number"].apply(normalize_plate)
        if "Occupied Vehicle Number" in df.columns
        else pd.Series(None, index=df.index)
    )
    df["Placa"] = occupied_plate.fillna(assigned_plate)

    def classify_operator(op):
        if pd.isna(op):
            return "Desconhecido"
        s = str(op).strip()
        sl = s.lower()
        if sl == "system":
            return "Sistema (Automático)"
        if sl == "spx@shopee.com":
            return "Sistema SPX"
        if "@" in s:
            return "Analista (@shopee.com)"
        if re.match(r"^\[ops", s, flags=re.IGNORECASE):
            return "Funcionário/Ops ([ops])"
        return "Motorista / App"

    df["Op_Category"] = df["Operator"].apply(classify_operator)
    return df


@st.cache_data(show_spinner="Lendo QueueList...")
def load_queue_list(files_payload: list[tuple[str, bytes]]) -> pd.DataFrame:
    frames = []
    for fname, raw_bytes in files_payload:
        lower = fname.lower()
        if lower.endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                for m in sorted(zf.namelist()):
                    if not m.endswith("/") and m.lower().endswith(".csv") and not m.startswith("__MACOSX"):
                        sub = read_csv_bytes(zf.read(m))
                        if sub is not None and not sub.empty:
                            frames.append(sub)
        elif lower.endswith((".xlsx", ".xls")):
            frames.append(pd.read_excel(io.BytesIO(raw_bytes)))
        elif lower.endswith(".csv"):
            sub = read_csv_bytes(raw_bytes)
            if sub is not None and not sub.empty:
                frames.append(sub)

    if not frames:
        return pd.DataFrame()

    q = pd.concat(frames, ignore_index=True)
    q.columns = [str(c).strip() for c in q.columns]
    q["Placa"] = q["Vehicle Number"].apply(normalize_plate) if "Vehicle Number" in q.columns else None
    q["Chegada_Galpao"] = (
        pd.to_datetime(q["Add to Queue Time"], errors="coerce")
        if "Add to Queue Time" in q.columns
        else pd.NaT
    )
    q["Date"] = q["Chegada_Galpao"].dt.date
    q["Hour"] = q["Chegada_Galpao"].dt.hour
    q["Status_Operacional"] = (
        q["Status"].apply(normalize_queue_status)
        if "Status" in q.columns
        else "Desconhecido"
    )

    if "Waiting Time" in q.columns:
        raw_w = q["Waiting Time"].astype(str).str.strip()
        td_full = pd.to_timedelta(raw_w, errors="coerce")
        td_short = pd.to_timedelta("00:" + raw_w, errors="coerce")
        q["Queue_Wait_Min"] = np.where(
            td_full.notna(),
            td_full.dt.total_seconds() / 60.0,
            td_short.dt.total_seconds() / 60.0,
        )
    else:
        q["Queue_Wait_Min"] = np.nan

    return q.drop_duplicates(subset=[c for c in q.columns if c != "Chegada_Galpao"]).reset_index(drop=True)


# =========================================================
# 3. ESTADO DAS MESAS, CICLOS E UNIFICAÇÃO DE PLACAS
# =========================================================
@st.cache_data(show_spinner="Calculando estado das mesas, ciclos e placas...")
def compute_all_metrics(df: pd.DataFrame, queue_df: pd.DataFrame):
    dock_df = df[df["Dock Name"].notna()].copy()
    occ_rows, idle_rows, dock_state_rows = [], [], []

    for dock, g in dock_df.groupby("Dock Name"):
        g = g.sort_values(["dt", "orig_idx"], ascending=[True, False])
        opened_ever = (g["Action"] == "Activate").any()
        is_active = False
        current_occ = None
        last_free_time = None
        last_free_event = None
        last_free_plate = None

        for _, row in g.iterrows():
            act = row["Action"]
            t = row["dt"]
            placa = row.get("Placa")
            active_flag = str(row.get("Active", "")).strip()

            if act == "Activate":
                is_active = True
                last_free_time = t
                last_free_event = "Activate (Abertura)"
                last_free_plate = None
            elif act == "Deactivate":
                is_active = False
                last_free_time = None
            elif act == "Occupy":
                if last_free_time is not None and is_active:
                    gap_min = (t - last_free_time).total_seconds() / 60.0
                    if 0 <= gap_min <= 240:
                        idle_rows.append(
                            {
                                "Dock Name": dock,
                                "Date": t.date(),
                                "Hour": t.hour,
                                "Prev Event": last_free_event,
                                "Idle Min": gap_min,
                                "Placa": placa,
                                "Placa_Anterior": last_free_plate,
                                "Operator": row["Operator"],
                            }
                        )
                current_occ = {
                    "Dock Name": dock,
                    "Date": t.date(),
                    "Hour": t.hour,
                    "Occupy Time": t,
                    "Placa": placa,
                    "Queue": row.get("Occupied Queue Number"),
                    "Occupy Op": row["Operator"],
                    "Occupy Cat": row["Op_Category"],
                }
                last_free_time = None
                if active_flag == "Unavailable":
                    is_active = False
            elif act == "Release":
                if current_occ is not None:
                    dur_min = (t - current_occ["Occupy Time"]).total_seconds() / 60.0
                    if 0 <= dur_min <= 360:
                        current_occ["Release Time"] = t
                        current_occ["Release Op"] = row["Operator"]
                        current_occ["Release Cat"] = row["Op_Category"]
                        current_occ["Duration Min"] = dur_min
                        occ_rows.append(current_occ)
                    current_occ = None
                if active_flag == "Available":
                    is_active = True
                    last_free_time = t
                    last_free_event = "Release (Troca)"
                    last_free_plate = placa
                else:
                    is_active = False
                    last_free_time = None

        dock_state_rows.append(
            {
                "Dock Name": dock,
                "Foi_Aberta": bool(opened_ever),
                "Ativa_No_Fim": bool(is_active),
                "Elegivel_Aberta_Ativa": bool(opened_ever and is_active),
                "Ultima_Acao": g.iloc[-1]["Action"],
                "Ultima_Atualizacao": g.iloc[-1]["dt"],
            }
        )

    dock_state_df = pd.DataFrame(dock_state_rows)
    occ_df = pd.DataFrame(occ_rows)
    idle_df = pd.DataFrame(idle_rows)

    # Cruza QueueList com DockLog sem duplicar placa
    journey_df = pd.DataFrame()
    if not queue_df.empty:
        merged = queue_df.copy()
        if not occ_df.empty:
            occ_sub = occ_df[["Placa", "Queue", "Occupy Time", "Release Time", "Dock Name", "Duration Min", "Release Cat"]].copy()
            merged = merged.merge(
                occ_sub,
                left_on=["Placa", "Queue Number"],
                right_on=["Placa", "Queue"],
                how="left",
            )
            merged = merged.sort_values("Occupy Time").drop_duplicates(subset=["Placa", "Queue Number"], keep="last")
            merged["Ate_Encostar_Min"] = (merged["Occupy Time"] - merged["Chegada_Galpao"]).dt.total_seconds() / 60.0
            merged["Ate_Encostar_Min"] = merged["Ate_Encostar_Min"].where(
                (merged["Ate_Encostar_Min"] >= 0) & (merged["Ate_Encostar_Min"] <= 480)
            )
            merged["Pareado_DockLog"] = merged["Occupy Time"].notna()
        else:
            merged["Dock Name"] = None
            merged["Ate_Encostar_Min"] = np.nan
            merged["Pareado_DockLog"] = False

        merged["Espera_SLA_Min"] = merged["Ate_Encostar_Min"].fillna(merged["Queue_Wait_Min"])
        journey_df = merged

    # Cadastro mestre unificado por Placa (sem contagem dupla entre bases)
    d_plates = set(df["Placa"].dropna().unique())
    q_plates = set(queue_df["Placa"].dropna().unique()) if not queue_df.empty and "Placa" in queue_df.columns else set()
    all_plates = sorted(d_plates | q_plates)

    master_rows = []
    for p in all_plates:
        in_d = p in d_plates
        in_q = p in q_plates
        src = "DockLog + QueueList" if (in_d and in_q) else ("Apenas DockLog" if in_d else "Apenas QueueList")
        p_occ = occ_df[occ_df["Placa"] == p] if not occ_df.empty else pd.DataFrame()
        p_j = journey_df[journey_df["Placa"] == p] if not journey_df.empty else pd.DataFrame()
        master_rows.append(
            {
                "Placa": p,
                "Origem_Bases": src,
                "Mesas": ", ".join(sorted(p_occ["Dock Name"].dropna().unique())) if not p_occ.empty else "",
                "Ciclos": int(len(p_occ)),
                "Ocup_Media_Min": float(p_occ["Duration Min"].mean()) if not p_occ.empty else np.nan,
                "Estouro_Ocup_10m": int((p_occ["Duration Min"] > SLA_OCC_MAX).sum()) if not p_occ.empty else 0,
                "Status_QueueList": p_j["Status_Operacional"].iloc[-1] if not p_j.empty else "Sem registro na fila",
                "Espera_Media_Min": float(p_j["Espera_SLA_Min"].mean()) if not p_j.empty and p_j["Espera_SLA_Min"].notna().any() else np.nan,
                "Estouro_Espera_40m": int((p_j["Espera_SLA_Min"] > SLA_WAIT_MAX).sum()) if not p_j.empty and p_j["Espera_SLA_Min"].notna().any() else 0,
            }
        )
    master_plates_df = pd.DataFrame(master_rows)

    return dock_state_df, occ_df, idle_df, journey_df, master_plates_df


def apply_band_filter(series: pd.Series, band: str, sla_max: float) -> pd.Series:
    if band == "Todos":
        return pd.Series(True, index=series.index)
    if band == "Dentro do SLA":
        return series <= sla_max
    if band == "Estouro SLA":
        return series > sla_max
    if band == "0 - 5 min":
        return series.between(0, 5)
    if band == "5 - 10 min":
        return series.gt(5) & series.le(10)
    if band == "10 - 20 min":
        return series.gt(10) & series.le(20)
    if band == "> 20 min":
        return series > 20
    return pd.Series(True, index=series.index)


def apply_plotly_neon(fig, title: str, x_title: str = "", y_title: str = "", rotate_x: bool = False):
    fig.update_layout(
        title=dict(text=title, font=dict(color="#FFFFFF", size=16)),
        paper_bgcolor=CARD_DARK,
        plot_bgcolor="#0E1218",
        font=dict(color="#E6EDF3"),
        xaxis=dict(title=x_title, gridcolor="#212833", tickangle=-45 if rotate_x else 0),
        yaxis=dict(title=y_title, gridcolor="#212833"),
        legend=dict(bgcolor="rgba(20,24,31,0.85)", bordercolor=BORDER_DARK, borderwidth=1),
        margin=dict(t=55, b=50, l=45, r=20),
    )
    return fig


# =========================================================
# 4. SIDEBAR: UPLOAD + FILTROS EM LISTA SUSPENSA
# =========================================================
with st.sidebar:
    st.markdown(f"<h3 style='color:{NEON_GLOW};margin-top:0;'>📂 Importação</h3>", unsafe_allow_html=True)
    zip_uploads = st.file_uploader("1. ZIP / CSVs DockLog", type=["zip", "csv"], accept_multiple_files=True)
    queue_uploads = st.file_uploader("2. QueueList (Expedição)", type=["csv", "xlsx", "xls", "zip"], accept_multiple_files=True)

if not zip_uploads:
    st.info("Envie o **.zip** com os CSVs do `DockLog` e, se desejar, o **`QueueList_*.csv`** na barra lateral.")
    st.stop()

df = load_docklog_zip([(f.name, f.getvalue()) for f in zip_uploads])
if df.empty or "Action" not in df.columns or "Dock Name" not in df.columns:
    st.error("CSV do DockLog inválido: verifique `Update Time`, `Operator`, `Dock Name` e `Action`.")
    st.stop()

queue_df = load_queue_list([(f.name, f.getvalue()) for f in queue_uploads]) if queue_uploads else pd.DataFrame()
dock_state_df, occ_df, idle_df, journey_df, master_plates_df = compute_all_metrics(df, queue_df)

with st.sidebar:
    st.divider()
    st.markdown(f"<h3 style='color:{NEON_GLOW};'>🎛️ Filtros (Lista Suspensa)</h3>", unsafe_allow_html=True)

    dock_mode = st.selectbox(
        "Estado da Mesa",
        ["Apenas abertas e ativas", "Todas que foram abertas", "Todas (inclui fechadas/inativas)"],
        index=0,
    )
    if dock_mode == "Apenas abertas e ativas":
        eligible_docks = sorted(dock_state_df[dock_state_df["Elegivel_Aberta_Ativa"]]["Dock Name"].unique())
    elif dock_mode == "Todas que foram abertas":
        eligible_docks = sorted(dock_state_df[dock_state_df["Foi_Aberta"]]["Dock Name"].unique())
    else:
        eligible_docks = sorted(dock_state_df["Dock Name"].unique())

    docks_opt = ["Todas (ativas)"] + eligible_docks
    sel_dock = st.selectbox("Mesa / Bancada", docks_opt, index=0)

    dates_opt = ["Todas"] + [str(d) for d in sorted(df["Date"].unique())]
    sel_date = st.selectbox("Data", dates_opt, index=0)

    occ_bands = ["Todos", "Dentro do SLA", "Estouro SLA", "0 - 5 min", "5 - 10 min", "10 - 20 min", "> 20 min"]
    sel_occ_band = st.selectbox("Tempo de Ocupação", occ_bands, index=0)

    idle_bands = ["Todos", "Dentro do SLA", "Estouro SLA", "0 - 5 min", "5 - 10 min", "10 - 20 min", "> 20 min"]
    sel_idle_band = st.selectbox("Tempo de Ociosidade", idle_bands, index=0)

    plates_opt = ["Todas"] + (sorted(master_plates_df["Placa"].dropna().unique()) if not master_plates_df.empty else [])
    sel_plate = st.selectbox("Placa do Motorista (Unificada)", plates_opt, index=0)

    src_opt = ["Todas", "DockLog + QueueList", "Apenas DockLog", "Apenas QueueList"]
    sel_src = st.selectbox("Origem da Placa", src_opt, index=0)

    cats_opt = ["Todos"] + sorted(df["Op_Category"].unique())
    sel_cat = st.selectbox("Perfil do Operador", cats_opt, index=0)

    hours_opt = ["Todas"] + [f"{h:02d}h" for h in range(24)]
    sel_hour = st.selectbox("Hora", hours_opt, index=0)

    if not journey_df.empty:
        status_opt = ["Todos"] + sorted(journey_df["Status_Operacional"].dropna().unique())
        sel_status = st.selectbox("Status na Fila (QueueList)", status_opt, index=0)
    else:
        sel_status = "Todos"

# Filtra placas unificadas por origem
valid_plates = set(master_plates_df["Placa"]) if not master_plates_df.empty else set()
if sel_src != "Todas" and not master_plates_df.empty:
    valid_plates = set(master_plates_df[master_plates_df["Origem_Bases"] == sel_src]["Placa"])

# Aplicação dos filtros (sempre respeitando mesas elegíveis)
occ_f = occ_df.copy()
if not occ_f.empty:
    occ_f = occ_f[occ_f["Dock Name"].isin(eligible_docks)]
    if sel_dock != "Todas (ativas)":
        occ_f = occ_f[occ_f["Dock Name"] == sel_dock]
    if sel_date != "Todas":
        occ_f = occ_f[occ_f["Date"].astype(str) == sel_date]
    if sel_plate != "Todas":
        occ_f = occ_f[occ_f["Placa"] == sel_plate]
    elif sel_src != "Todas":
        occ_f = occ_f[occ_f["Placa"].isin(valid_plates)]
    if sel_hour != "Todas":
        occ_f = occ_f[occ_f["Hour"] == int(sel_hour[:2])]
    occ_f = occ_f[apply_band_filter(occ_f["Duration Min"], sel_occ_band, SLA_OCC_MAX)]

idle_f = idle_df.copy()
if not idle_f.empty:
    idle_f = idle_f[idle_f["Dock Name"].isin(eligible_docks)]
    if sel_dock != "Todas (ativas)":
        idle_f = idle_f[idle_f["Dock Name"] == sel_dock]
    if sel_date != "Todas":
        idle_f = idle_f[idle_f["Date"].astype(str) == sel_date]
    if sel_plate != "Todas":
        idle_f = idle_f[(idle_f["Placa"] == sel_plate) | (idle_f["Placa_Anterior"] == sel_plate)]
    if sel_hour != "Todas":
        idle_f = idle_f[idle_f["Hour"] == int(sel_hour[:2])]
    idle_f = idle_f[apply_band_filter(idle_f["Idle Min"], sel_idle_band, SLA_IDLE_MAX)]

journey_f = journey_df.copy()
if not journey_f.empty:
    if sel_date != "Todas":
        journey_f = journey_f[journey_f["Date"].astype(str) == sel_date]
    if sel_dock != "Todas (ativas)":
        journey_f = journey_f[journey_f["Dock Name"].fillna("") == sel_dock]
    if sel_plate != "Todas":
        journey_f = journey_f[journey_f["Placa"] == sel_plate]
    elif sel_src != "Todas":
        journey_f = journey_f[journey_f["Placa"].isin(valid_plates)]
    if sel_hour != "Todas":
        journey_f = journey_f[journey_f["Hour"] == int(sel_hour[:2])]
    if sel_status != "Todos":
        journey_f = journey_f[journey_f["Status_Operacional"] == sel_status]

df_f = df.copy()
df_f = df_f[df_f["Dock Name"].isna() | df_f["Dock Name"].isin(eligible_docks)]
if sel_dock != "Todas (ativas)":
    df_f = df_f[df_f["Dock Name"] == sel_dock]
if sel_date != "Todas":
    df_f = df_f[df_f["Date"].astype(str) == sel_date]
if sel_plate != "Todas":
    df_f = df_f[df_f["Placa"] == sel_plate]
if sel_cat != "Todos":
    df_f = df_f[df_f["Op_Category"] == sel_cat]
if sel_hour != "Todas":
    df_f = df_f[df_f["Hour"] == int(sel_hour[:2])]

plates_f = master_plates_df.copy()
if not plates_f.empty:
    if sel_src != "Todas":
        plates_f = plates_f[plates_f["Origem_Bases"] == sel_src]
    if sel_plate != "Todas":
        plates_f = plates_f[plates_f["Placa"] == sel_plate]


# =========================================================
# 5. KPIs (COM PLACAS ÚNICAS SEM DUPLICIDADE)
# =========================================================
avg_idle = idle_f["Idle Min"].mean() if not idle_f.empty else 0.0
avg_occ = occ_f["Duration Min"].mean() if not occ_f.empty else 0.0
wait_series = (
    journey_f["Espera_SLA_Min"].dropna()
    if not journey_f.empty and "Espera_SLA_Min" in journey_f.columns
    else pd.Series(dtype=float)
)
avg_wait = wait_series.mean() if not wait_series.empty else 0.0

sla_idle_pct = (idle_f["Idle Min"] <= SLA_IDLE_MAX).mean() * 100 if not idle_f.empty else 0.0
sla_occ_pct = (occ_f["Duration Min"] <= SLA_OCC_MAX).mean() * 100 if not occ_f.empty else 0.0
sla_wait_pct = (wait_series <= SLA_WAIT_MAX).mean() * 100 if not wait_series.empty else 0.0

c1, c2, c3, c4 = st.columns(4)

def kpi_box(col, title, val, sub, status):
    col.markdown(
        f"""
        <div class="kpi-card {status}">
            <div class="kpi-label">{title}</div>
            <div class="kpi-value">{val}</div>
            <div class="kpi-sub">{sub}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

kpi_box(c1, "Bancada Vazia (Meta ≤ 3m)", f"{avg_idle:.1f} min", f"SLA: {sla_idle_pct:.1f}%", "ok" if avg_idle <= SLA_IDLE_MAX else "alert")
kpi_box(c2, "Bancada Ocupada (Meta ≤ 10m)", f"{avg_occ:.1f} min", f"SLA: {sla_occ_pct:.1f}%", "ok" if avg_occ <= SLA_OCC_MAX else "alert")
kpi_box(c3, "Espera Motorista (Meta ≤ 40m)", f"{avg_wait:.1f} min", f"SLA: {sla_wait_pct:.1f}%", "ok" if avg_wait <= SLA_WAIT_MAX else "alert")
kpi_box(c4, "Placas Únicas (Sem Duplicar)", f"{len(plates_f)}", f"{len(eligible_docks)} mesas elegíveis", "")

pos, neg = [], []
if not occ_f.empty:
    auto_pct = (occ_f["Release Cat"] == "Sistema (Automático)").mean() * 100
    pos.append(f"<b>Automação de liberação:</b> <b>{auto_pct:.1f}%</b> encerradas pelo sistema.")
    pos.append(f"<b>Aderência bancada vazia (≤ 3m):</b> <b>{sla_idle_pct:.1f}%</b> dentro da meta.")
    pos.append(f"<b>Base unificada:</b> <b>{len(plates_f)}</b> placas únicas auditadas sem contagem dupla.")

    neg.append(f"<b>Ocupação > 10 min:</b> aderência de <b>{sla_occ_pct:.1f}%</b> (média {avg_occ:.1f} min).")
    neg.append(f"<b>Ociosidade > 3 min:</b> aderência de <b>{sla_idle_pct:.1f}%</b> (média {avg_idle:.1f} min).")
    if not wait_series.empty:
        neg.append(f"<b>Espera > 40 min:</b> <b>{int((wait_series > SLA_WAIT_MAX).sum())}</b> ocorrências ({100 - sla_wait_pct:.1f}% fora do SLA).")
    else:
        neg.append(f"<b>Mesas fechadas excluídas:</b> {int((~dock_state_df['Elegivel_Aberta_Ativa']).sum())} bancadas fora do recorte ativo.")

p_col, n_col = st.columns(2)
with p_col:
    st.subheader("✅ 3 Pontos Positivos")
    for i, t in enumerate(pos[:3], 1):
        st.markdown(f"<div class='insight-pos'><b>#{i}</b> — {t}</div>", unsafe_allow_html=True)
with n_col:
    st.subheader("⚠️ 3 Pontos Negativos")
    for i, t in enumerate(neg[:3], 1):
        st.markdown(f"<div class='insight-neg'><b>#{i}</b> — {t}</div>", unsafe_allow_html=True)

st.divider()

# =========================================================
# 6. ABAS ANALÍTICAS
# =========================================================
tab1, tab2, tab3, tab4 = st.tabs([
    "📊 Mesas Abertas vs. SLA",
    "🚚 Placas Unificadas",
    "⏳ Fila & Status (QueueList)",
    "👤 Intervenções Manuais",
])

with tab1:
    if not occ_f.empty:
        dock_tbl = occ_f.groupby("Dock Name").agg(
            Ciclos=("Duration Min", "count"),
            Ocup_Media=("Duration Min", "mean"),
            SLA_Ocup_Pct=("Duration Min", lambda s: (s <= SLA_OCC_MAX).mean() * 100),
        )
        if not idle_f.empty:
            dock_tbl = dock_tbl.join(
                idle_f.groupby("Dock Name").agg(
                    Ocios_Media=("Idle Min", "mean"),
                    SLA_Ocios_Pct=("Idle Min", lambda s: (s <= SLA_IDLE_MAX).mean() * 100),
                )
            )
        dock_tbl = dock_tbl.reset_index().sort_values("Ocup_Media", ascending=False)

        fig_occ = px.bar(dock_tbl, x="Dock Name", y="Ocup_Media", text=dock_tbl["Ocup_Media"].round(1), color_discrete_sequence=[NEON_ORANGE])
        fig_occ.add_hline(y=SLA_OCC_MAX, line_dash="dash", line_color=ALERT_RED, annotation_text="Meta 10m")
        fig_occ.update_traces(texttemplate="%{text}m", textposition="outside")
        st.plotly_chart(apply_plotly_neon(fig_occ, "Tempo Médio de Ocupação por Mesa (Elegíveis)", "Mesa", "Minutos", True), use_container_width=True)

        if "Ocios_Media" in dock_tbl.columns:
            d_idle = dock_tbl.sort_values("Ocios_Media", ascending=False)
            fig_idle = px.bar(d_idle, x="Dock Name", y="Ocios_Media", text=d_idle["Ocios_Media"].round(1), color_discrete_sequence=[CYAN_ACCENT])
            fig_idle.add_hline(y=SLA_IDLE_MAX, line_dash="dash", line_color=ALERT_RED, annotation_text="Meta 3m")
            fig_idle.update_traces(texttemplate="%{text}m", textposition="outside")
            st.plotly_chart(apply_plotly_neon(fig_idle, "Tempo Médio de Ociosidade por Mesa (Elegíveis)", "Mesa", "Minutos", True), use_container_width=True)

        st.dataframe(dock_tbl.round(1), use_container_width=True, hide_index=True)

with tab2:
    if not plates_f.empty:
        src_counts = plates_f["Origem_Bases"].value_counts().reset_index()
        src_counts.columns = ["Origem", "Placas Únicas"]
        fig_src = px.bar(src_counts, x="Origem", y="Placas Únicas", text="Placas Únicas", color="Origem", color_discrete_sequence=[NEON_ORANGE, CYAN_ACCENT, AMBER_WARN])
        fig_src.update_traces(textposition="outside")
        st.plotly_chart(apply_plotly_neon(fig_src, "Placas Únicas por Origem (Sem Contagem Dupla)", "Origem", "Placas"), use_container_width=True)

        top_p = plates_f.dropna(subset=["Ocup_Media_Min"]).sort_values("Ocup_Media_Min", ascending=False).head(20)
        if not top_p.empty:
            fig_p = px.bar(top_p, x="Placa", y="Ocup_Media_Min", text=top_p["Ocup_Media_Min"].round(1), color_discrete_sequence=[NEON_GLOW])
            fig_p.add_hline(y=SLA_OCC_MAX, line_dash="dash", line_color=ALERT_RED, annotation_text="Meta 10m")
            fig_p.update_traces(texttemplate="%{text}m", textposition="outside")
            st.plotly_chart(apply_plotly_neon(fig_p, "Top 20 Placas por Ocupação Média", "Placa", "Minutos", True), use_container_width=True)

        st.dataframe(plates_f.round(1), use_container_width=True, hide_index=True)
        st.download_button("⬇️ Exportar Placas Unificadas (CSV)", plates_f.to_csv(index=False).encode("utf-8-sig"), "placas_unificadas.csv", "text/csv")

with tab3:
    if not journey_f.empty:
        st_counts = journey_f["Status_Operacional"].value_counts().reset_index()
        st_counts.columns = ["Status", "Veículos"]
        fig_st = px.bar(
            st_counts,
            x="Status",
            y="Veículos",
            text="Veículos",
            color="Status",
            color_discrete_map={
                "Pendente (Devolução)": AMBER_WARN,
                "Atribuído (Mesa/Carregando)": CYAN_ACCENT,
                "Em Espera (Análise Analista)": ALERT_RED,
                "Concluído / Finalizado": OK_GREEN,
            },
        )
        fig_st.update_traces(textposition="outside")
        st.plotly_chart(apply_plotly_neon(fig_st, "Distribuição por Status Operacional (QueueList)", "Status", "Veículos"), use_container_width=True)

        cols_show = [
            c for c in [
                "Queue Number", "Placa", "Driver Name", "Agency", "Status_Operacional",
                "Dock Name", "Chegada_Galpao", "Occupy Time", "Release Time",
                "Ate_Encostar_Min", "Queue_Wait_Min", "Pareado_DockLog",
            ] if c in journey_f.columns
        ]
        st.dataframe(journey_f[cols_show].round(1).head(500), use_container_width=True, hide_index=True)
    else:
        st.info("Envie o QueueList para monitorar status vivos e gargalos de analista.")

with tab4:
    analistas = df_f[df_f["Op_Category"] == "Analista (@shopee.com)"]
    if not analistas.empty:
        st.dataframe(pd.crosstab(analistas["Operator"], analistas["Action"], margins=True, margins_name="Total"), use_container_width=True)
    else:
        st.info("Sem intervenções de analistas no filtro atual.")
    if not occ_f.empty:
        st.download_button("⬇️ Exportar Ciclos Filtrados (CSV)", occ_f.to_csv(index=False).encode("utf-8-sig"), "ciclos_neon_sla.csv", "text/csv")
