import io
import re
import zipfile
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

# =========================================================
# 1. CONFIGURAÇÃO E METAS (SLA TARGETS)
# =========================================================
st.set_page_config(
    page_title="SPX DockLog Analytics | Neon Dark",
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

SLA_IDLE_MAX = 3.0       # Bancadas vazias: <= 3 min
SLA_OCC_MAX = 10.0       # Bancadas ocupadas: <= 10 min
SLA_WAIT_MAX = 40.0      # Espera do motorista: <= 40 min

st.markdown(
    f"""
    <style>
        .stApp {{
            background: radial-gradient(circle at top right, rgba(255, 90, 0, 0.10), transparent 35%), {BG_DARK};
            color: #F3F5F8;
            font-family: 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
        }}
        .neon-header {{
            background: linear-gradient(120deg, #12151B 0%, #1D1410 55%, #2B1408 100%);
            border: 1px solid {NEON_ORANGE};
            box-shadow: 0 0 22px rgba(255, 90, 0, 0.28);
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
        .kpi-card.ok {{
            border-top-color: {OK_GREEN};
            box-shadow: 0 0 14px rgba(0, 230, 118, 0.14);
        }}
        .kpi-card.alert {{
            border-top-color: {ALERT_RED};
            box-shadow: 0 0 16px rgba(255, 61, 87, 0.20);
        }}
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
        <h1>🔥 SPX DockLog Analytics — Controle Neon de Filas, Mesas e Placas</h1>
        <p>Metas ativas: <b>Bancada vazia ≤ 3 min</b> • <b>Bancada ocupada ≤ 10 min</b> • <b>Espera do motorista ≤ 40 min</b></p>
    </div>
    """,
    unsafe_allow_html=True,
)


# =========================================================
# 2. NORMALIZAÇÃO E LEITURA DE ARQUIVOS
# =========================================================
def normalize_plate(value) -> str | None:
    if pd.isna(value):
        return None
    cleaned = re.sub(r"[^A-Z0-9]", "", str(value).upper().strip())
    return cleaned or None


def read_csv_bytes(content: bytes) -> pd.DataFrame | None:
    for enc in ("utf-8-sig", "utf-8", "latin1"):
        try:
            df = pd.read_csv(io.BytesIO(content), encoding=enc, low_memory=False)
            if not df.empty:
                return df
        except Exception:
            continue
    return None


def read_driver_wait_file(filename: str, content: bytes) -> pd.DataFrame:
    lower = filename.lower()
    if lower.endswith((".xlsx", ".xls")):
        raw = pd.read_excel(io.BytesIO(content))
    else:
        raw = read_csv_bytes(content)
        if raw is None:
            return pd.DataFrame()

    raw.columns = [str(c).strip() for c in raw.columns]
    cols_lower = {c.lower(): c for c in raw.columns}

    wait_col = None
    for key in ("wait_min", "wait_minutes", "waiting_time", "tempo_espera", "espera_min", "espera", "duration", "wait"):
        for cl, orig in cols_lower.items():
            if key in cl:
                wait_col = orig
                break
        if wait_col:
            break

    if wait_col is None:
        return pd.DataFrame()

    vehicle_col = next((orig for cl, orig in cols_lower.items() if "vehicle" in cl or "placa" in cl), None)
    queue_col = next((orig for cl, orig in cols_lower.items() if "queue" in cl or "fila" in cl), None)
    dock_col = next((orig for cl, orig in cols_lower.items() if "dock" in cl or "mesa" in cl or "bancada" in cl), None)
    date_col = next((orig for cl, orig in cols_lower.items() if "date" in cl or "time" in cl or "data" in cl or "hora" in cl), None)

    out = pd.DataFrame()
    vals = raw[wait_col]
    if pd.api.types.is_numeric_dtype(vals):
        out["Wait Min"] = pd.to_numeric(vals, errors="coerce")
    else:
        s = vals.astype(str).str.strip()
        td = pd.to_timedelta(s, errors="coerce")
        num = pd.to_numeric(s.str.replace(",", ".").str.extract(r"([0-9]+(?:\.[0-9]+)?)")[0], errors="coerce")
        out["Wait Min"] = np.where(td.notna(), td.dt.total_seconds() / 60.0, num)

    out["Placa"] = raw[vehicle_col].apply(normalize_plate) if vehicle_col else None
    out["Queue"] = raw[queue_col].astype(str).str.strip() if queue_col else None
    out["Dock Name"] = raw[dock_col].astype(str).str.strip() if dock_col else None

    if date_col:
        dt = pd.to_datetime(raw[date_col], errors="coerce")
        out["Date"] = dt.dt.date
        out["Hour"] = dt.dt.hour

    out = out.dropna(subset=["Wait Min"])
    out = out[(out["Wait Min"] >= 0) & (out["Wait Min"] <= 720)]
    out["Source"] = "Base Externa Motorista"
    return out


@st.cache_data(show_spinner="Consolidando ZIP de CSVs e unificando placas...")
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
                        if not m.endswith("/") and m.lower().endswith(".csv") and not m.startswith("__MACOSX")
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


@st.cache_data(show_spinner="Calculando ciclos de ocupação, ociosidade e fila...")
def compute_metrics(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    dock_df = df[df["Dock Name"].notna()].copy()
    occ_rows, idle_rows = [], []

    for dock, g in dock_df.groupby("Dock Name"):
        g = g.sort_values(["dt", "orig_idx"], ascending=[True, False])
        current_occ = None
        last_free_time = None
        last_free_event = None
        last_free_plate = None
        dock_active = True

        for _, row in g.iterrows():
            act = row["Action"]
            t = row["dt"]
            placa = row.get("Placa")

            if act == "Activate":
                dock_active = True
                last_free_time = t
                last_free_event = "Activate (Abertura)"
                last_free_plate = None
            elif act == "Deactivate":
                dock_active = False
                last_free_time = None
            elif act == "Occupy":
                if last_free_time is not None and dock_active:
                    gap_min = (t - last_free_time).total_seconds() / 60.0
                    if 0 <= gap_min <= 240:
                        idle_rows.append(
                            {
                                "Dock Name": dock,
                                "Date": t.date(),
                                "Hour": t.hour,
                                "Prev Event": last_free_event,
                                "Idle Min": gap_min,
                                "SLA_OK": gap_min <= SLA_IDLE_MAX,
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
            elif act == "Release":
                if current_occ is not None:
                    dur_min = (t - current_occ["Occupy Time"]).total_seconds() / 60.0
                    if 0 <= dur_min <= 360:
                        current_occ["Release Time"] = t
                        current_occ["Release Op"] = row["Operator"]
                        current_occ["Release Cat"] = row["Op_Category"]
                        current_occ["Duration Min"] = dur_min
                        current_occ["SLA_OK"] = dur_min <= SLA_OCC_MAX
                        occ_rows.append(current_occ)
                    current_occ = None
                if str(row.get("Active", "")) == "Available":
                    dock_active = True
                    last_free_time = t
                    last_free_event = "Release (Troca)"
                    last_free_plate = placa
                else:
                    dock_active = False
                    last_free_time = None

    occ_df = pd.DataFrame(occ_rows)
    idle_df = pd.DataFrame(idle_rows)

    assigns = df[df["Action"] == "Assign"][
        ["dt", "Date", "Placa", "Assigned Queue Number"]
    ].dropna(subset=["Placa", "Assigned Queue Number"])
    assigns = (
        assigns.groupby(["Date", "Placa", "Assigned Queue Number"])["dt"]
        .min()
        .reset_index()
        .rename(columns={"dt": "Assign_Time", "Assigned Queue Number": "Queue"})
    )
    occupies = df[df["Action"] == "Occupy"][
        ["dt", "Date", "Hour", "Dock Name", "Placa", "Occupied Queue Number"]
    ].dropna(subset=["Placa", "Occupied Queue Number"]).rename(
        columns={"dt": "Occupy_Time", "Occupied Queue Number": "Queue"}
    )
    wait_fallback = occupies.merge(assigns, on=["Date", "Placa", "Queue"], how="inner")
    if not wait_fallback.empty:
        wait_fallback["Wait Min"] = (wait_fallback["Occupy_Time"] - wait_fallback["Assign_Time"]).dt.total_seconds() / 60.0
        wait_fallback = wait_fallback[(wait_fallback["Wait Min"] >= 0) & (wait_fallback["Wait Min"] <= 480)]
        wait_fallback["Source"] = "Fallback DockLog (Assign->Occupy)"

    return occ_df, idle_df, wait_fallback


def build_plate_summary(occ_f: pd.DataFrame, idle_f: pd.DataFrame, wait_f: pd.DataFrame) -> pd.DataFrame:
    if occ_f.empty or "Placa" not in occ_f.columns:
        return pd.DataFrame()

    base = occ_f.dropna(subset=["Placa"]).groupby("Placa").agg(
        Ciclos=("Duration Min", "count"),
        Mesas=("Dock Name", lambda s: ", ".join(sorted(s.dropna().unique()))),
        Ocup_Media_Min=("Duration Min", "mean"),
        Ocup_Max_Min=("Duration Min", "max"),
        Estouro_Ocup_10m=("Duration Min", lambda s: int((s > SLA_OCC_MAX).sum())),
        Release_Manual=("Release Cat", lambda s: int((s != "Sistema (Automático)").sum())),
    )

    if not idle_f.empty and "Placa" in idle_f.columns:
        idle_plate = idle_f.dropna(subset=["Placa"]).groupby("Placa").agg(
            Ocios_Media_Min=("Idle Min", "mean"),
            Estouro_Ocios_3m=("Idle Min", lambda s: int((s > SLA_IDLE_MAX).sum())),
        )
        base = base.join(idle_plate, how="left")

    if not wait_f.empty and "Placa" in wait_f.columns:
        wait_plate = wait_f.dropna(subset=["Placa"]).groupby("Placa").agg(
            Espera_Media_Min=("Wait Min", "mean"),
            Espera_Max_Min=("Wait Min", "max"),
            Estouro_Espera_40m=("Wait Min", lambda s: int((s > SLA_WAIT_MAX).sum())),
        )
        base = base.join(wait_plate, how="left")

    base = base.reset_index()
    est_occ = base["Estouro_Ocup_10m"].fillna(0)
    est_idle = base["Estouro_Ocios_3m"].fillna(0) if "Estouro_Ocios_3m" in base.columns else 0
    est_wait = base["Estouro_Espera_40m"].fillna(0) if "Estouro_Espera_40m" in base.columns else 0
    base["SLA_Geral_OK"] = (est_occ == 0) & (est_idle == 0) & (est_wait == 0)
    return base.sort_values(["Estouro_Ocup_10m", "Ocup_Media_Min"], ascending=[False, False])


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


def build_insights(df_f, occ_f, idle_f, wait_f):
    pos, neg = [], []
    if occ_f.empty:
        return ["Sem ciclos completos no filtro atual."], ["Ajuste os filtros de mesa, ocupação ou ociosidade."]

    total = len(occ_f)
    occ_sla = (occ_f["Duration Min"] <= SLA_OCC_MAX).mean() * 100
    auto_pct = (occ_f["Release Cat"] == "Sistema (Automático)").mean() * 100

    dock_occ = occ_f.groupby("Dock Name")["Duration Min"].agg(["count", "mean"])
    best_dock = dock_occ[dock_occ["count"] >= 3].sort_values("mean").head(1)
    if not best_dock.empty:
        pos.append(f"<b>Mesa mais rápida:</b> <b>{best_dock.index[0]}</b> com média de <b>{best_dock['mean'].iloc[0]:.1f} min</b> em {int(best_dock['count'].iloc[0])} ciclos.")
    else:
        pos.append(f"<b>Automação de liberação:</b> <b>{auto_pct:.1f}%</b> dos encerramentos feitos pelo sistema.")

    if not idle_f.empty:
        idle_sla = (idle_f["Idle Min"] <= SLA_IDLE_MAX).mean() * 100
        pos.append(f"<b>Aderência de bancada vazia (≤ {SLA_IDLE_MAX:.0f}m):</b> <b>{idle_sla:.1f}%</b> dentro do target (mediana {idle_f['Idle Min'].median():.1f} min).")
    else:
        pos.append(f"<b>Rastreabilidade por placa:</b> <b>{occ_f['Placa'].nunique()}</b> placas distintas auditadas no recorte.")

    if not wait_f.empty:
        wait_sla = (wait_f["Wait Min"] <= SLA_WAIT_MAX).mean() * 100
        pos.append(f"<b>SLA de espera (≤ {SLA_WAIT_MAX:.0f}m):</b> <b>{wait_sla:.1f}%</b> dos veículos dentro da meta.")
    else:
        pos.append(f"<b>Volume concluído:</b> <b>{total}</b> ciclos completos no filtro atual.")

    neg.append(f"<b>Meta de ocupação (≤ {SLA_OCC_MAX:.0f}m):</b> <b>{occ_sla:.1f}%</b> de aderência (média {occ_f['Duration Min'].mean():.1f} min; máx. {occ_f['Duration Min'].max():.0f} min).")

    if not idle_f.empty:
        idle_sla = (idle_f["Idle Min"] <= SLA_IDLE_MAX).mean() * 100
        worst_idle = idle_f.groupby("Dock Name")["Idle Min"].mean().sort_values(ascending=False).iloc[0]
        neg.append(f"<b>Bancadas vazias > {SLA_IDLE_MAX:.0f}m:</b> <b>{idle_sla:.1f}%</b> dentro da meta; gargalo em <b>{worst_idle.name}</b> ({idle_f.groupby('Dock Name')['Idle Min'].mean().max():.1f} min).")
    else:
        neg.append("<b>Ociosidade sem registros:</b> nenhum intervalo válido no recorte.")

    if not wait_f.empty:
        viol = int((wait_f["Wait Min"] > SLA_WAIT_MAX).sum())
        neg.append(f"<b>Motoristas > {SLA_WAIT_MAX:.0f}m de espera:</b> <b>{viol}</b> ocorrências ({viol / len(wait_f) * 100:.1f}%).")
    else:
        rem_q = int((df_f["Action"] == "Remove Assigned Queue").sum())
        neg.append(f"<b>Intervenções manuais:</b> {rem_q} remoções de fila e {int((occ_f['Release Cat'] != 'Sistema (Automático)').sum())} liberações manuais.")

    return pos[:3], neg[:3]


# =========================================================
# 3. SIDEBAR: UPLOAD + FILTROS (MESA, OCUPAÇÃO, OCIOSIDADE)
# =========================================================
with st.sidebar:
    st.markdown(f"<h3 style='color:{NEON_GLOW};margin-top:0;'>📂 Bases de Dados</h3>", unsafe_allow_html=True)
    zip_uploads = st.file_uploader("1. Pasta .ZIP com CSVs (DockLog)", type=["zip", "csv"], accept_multiple_files=True)
    wait_upload = st.file_uploader("2. Base de Espera do Motorista (Opcional)", type=["csv", "xlsx", "xls"], accept_multiple_files=False)

if not zip_uploads:
    st.info("Envie na barra lateral o arquivo **.zip** com os CSVs do `DockLog` (e, se desejar, a base de espera do motorista).")
    st.stop()

df = load_docklog_zip([(f.name, f.getvalue()) for f in zip_uploads])
if df.empty or "Action" not in df.columns or "Dock Name" not in df.columns:
    st.error("Arquivo inválido: verifique se os CSVs possuem `Update Time`, `Operator`, `Dock Name` e `Action`.")
    st.stop()

occ_df, idle_df, wait_fallback = compute_metrics(df)

if wait_upload is not None:
    wait_df = read_driver_wait_file(wait_upload.name, wait_upload.getvalue())
    if wait_df.empty:
        st.warning("Coluna de espera não reconhecida na base externa; usando fallback `Assign -> Occupy`.")
        wait_df = wait_fallback
else:
    wait_df = wait_fallback

with st.sidebar:
    st.divider()
    st.markdown(f"<h3 style='color:{NEON_GLOW};'>🎛️ Filtros Operacionais</h3>", unsafe_allow_html=True)

    dates_opt = sorted(df["Date"].unique())
    sel_dates = st.multiselect("Datas", dates_opt, default=dates_opt)

    docks_opt = sorted(df["Dock Name"].dropna().unique())
    sel_docks = st.multiselect("Mesa / Bancada", docks_opt, default=docks_opt)

    occ_max_val = float(np.ceil(occ_df["Duration Min"].max())) if not occ_df.empty else 60.0
    occ_range = st.slider("Tempo de Ocupação (min)", min_value=0.0, max_value=max(15.0, occ_max_val), value=(0.0, max(15.0, occ_max_val)), step=1.0)

    idle_max_val = float(np.ceil(idle_df["Idle Min"].max())) if not idle_df.empty else 30.0
    idle_range = st.slider("Tempo de Ociosidade (min)", min_value=0.0, max_value=max(10.0, idle_max_val), value=(0.0, max(10.0, idle_max_val)), step=1.0)

    plates_opt = sorted(df["Placa"].dropna().unique())
    sel_plates = st.multiselect("Placa do Motorista", plates_opt, default=[])

    cats_opt = sorted(df["Op_Category"].unique())
    sel_cats = st.multiselect("Perfil do Operador", cats_opt, default=cats_opt)

    hour_range = st.slider("Faixa Horária", 0, 23, (0, 23))

# Aplicação dos filtros
occ_f = occ_df.copy()
if not occ_f.empty:
    occ_f = occ_f[
        occ_f["Date"].isin(sel_dates)
        & occ_f["Dock Name"].isin(sel_docks)
        & occ_f["Hour"].between(hour_range[0], hour_range[1])
        & occ_f["Duration Min"].between(occ_range[0], occ_range[1])
    ]
    if sel_plates:
        occ_f = occ_f[occ_f["Placa"].isin(sel_plates)]

idle_f = idle_df.copy()
if not idle_f.empty:
    idle_f = idle_f[
        idle_f["Date"].isin(sel_dates)
        & idle_f["Dock Name"].isin(sel_docks)
        & idle_f["Hour"].between(hour_range[0], hour_range[1])
        & idle_f["Idle Min"].between(idle_range[0], idle_range[1])
    ]
    if sel_plates:
        idle_f = idle_f[idle_f["Placa"].isin(sel_plates) | idle_f["Placa_Anterior"].isin(sel_plates)]

df_f = df[
    df["Date"].isin(sel_dates)
    & df["Op_Category"].isin(sel_cats)
    & df["Hour"].between(hour_range[0], hour_range[1])
    & (df["Dock Name"].isna() | df["Dock Name"].isin(sel_docks))
]
if sel_plates:
    df_f = df_f[df_f["Placa"].isin(sel_plates)]

wait_f = wait_df.copy()
if not wait_f.empty:
    if "Date" in wait_f.columns and wait_f["Date"].notna().any():
        wait_f = wait_f[wait_f["Date"].isin(sel_dates) | wait_f["Date"].isna()]
    if "Dock Name" in wait_f.columns and wait_f["Dock Name"].notna().any():
        wait_f = wait_f[wait_f["Dock Name"].isin(sel_docks) | wait_f["Dock Name"].isna()]
    if "Hour" in wait_f.columns and wait_f["Hour"].notna().any():
        wait_f = wait_f[wait_f["Hour"].between(hour_range[0], hour_range[1]) | wait_f["Hour"].isna()]
    if sel_plates and "Placa" in wait_f.columns:
        wait_f = wait_f[wait_f["Placa"].isin(sel_plates)]


# =========================================================
# 4. KPIs, 3 POSITIVOS E 3 NEGATIVOS
# =========================================================
avg_idle = idle_f["Idle Min"].mean() if not idle_f.empty else 0.0
avg_occ = occ_f["Duration Min"].mean() if not occ_f.empty else 0.0
avg_wait = wait_f["Wait Min"].mean() if not wait_f.empty else 0.0
sla_idle_pct = (idle_f["Idle Min"] <= SLA_IDLE_MAX).mean() * 100 if not idle_f.empty else 0.0
sla_occ_pct = (occ_f["Duration Min"] <= SLA_OCC_MAX).mean() * 100 if not occ_f.empty else 0.0
sla_wait_pct = (wait_f["Wait Min"] <= SLA_WAIT_MAX).mean() * 100 if not wait_f.empty else 0.0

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
kpi_box(c4, "Placas Unificadas", f"{occ_f['Placa'].nunique() if not occ_f.empty else 0}", f"{len(occ_f):,} ciclos".replace(",", "."), "")

pos_list, neg_list = build_insights(df_f, occ_f, idle_f, wait_f)
p_col, n_col = st.columns(2)
with p_col:
    st.subheader("✅ 3 Pontos Positivos")
    for i, item in enumerate(pos_list, 1):
        st.markdown(f"<div class='insight-pos'><b>#{i}</b> — {item}</div>", unsafe_allow_html=True)
with n_col:
    st.subheader("⚠️ 3 Pontos Negativos")
    for i, item in enumerate(neg_list, 1):
        st.markdown(f"<div class='insight-neg'><b>#{i}</b> — {item}</div>", unsafe_allow_html=True)

st.divider()

# =========================================================
# 5. ABAS ANALÍTICAS
# =========================================================
tab1, tab2, tab3, tab4 = st.tabs([
    "📊 Mesas vs. SLA",
    "🚚 Análise por Placa",
    "⏳ Espera do Motorista",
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

        fig_occ = px.bar(
            dock_tbl,
            x="Dock Name",
            y="Ocup_Media",
            text=dock_tbl["Ocup_Media"].round(1),
            color_discrete_sequence=[NEON_ORANGE],
        )
        fig_occ.add_hline(y=SLA_OCC_MAX, line_dash="dash", line_color=ALERT_RED, annotation_text=f"Meta {SLA_OCC_MAX:.0f}m")
        fig_occ.update_traces(texttemplate="%{text}m", textposition="outside")
        st.plotly_chart(apply_plotly_neon(fig_occ, "Tempo Médio de Ocupação por Mesa (Meta: 10 min)", "Mesa", "Média (min)", True), use_container_width=True)

        if "Ocios_Media" in dock_tbl.columns:
            d_idle = dock_tbl.sort_values("Ocios_Media", ascending=False)
            fig_idle = px.bar(
                d_idle,
                x="Dock Name",
                y="Ocios_Media",
                text=d_idle["Ocios_Media"].round(1),
                color_discrete_sequence=[CYAN_ACCENT],
            )
            fig_idle.add_hline(y=SLA_IDLE_MAX, line_dash="dash", line_color=ALERT_RED, annotation_text=f"Meta {SLA_IDLE_MAX:.0f}m")
            fig_idle.update_traces(texttemplate="%{text}m", textposition="outside")
            st.plotly_chart(apply_plotly_neon(fig_idle, "Tempo Médio de Ociosidade por Mesa (Meta: 3 min)", "Mesa", "Média (min)", True), use_container_width=True)

        st.dataframe(dock_tbl.round(1), use_container_width=True, hide_index=True)

with tab2:
    plate_tbl = build_plate_summary(occ_f, idle_f, wait_f)
    if plate_tbl.empty:
        st.info("Nenhuma placa encontrada para o filtro atual.")
    else:
        top_p = plate_tbl.head(20)
        fig_p = px.bar(
            top_p,
            x="Placa",
            y="Ocup_Media_Min",
            color="SLA_Geral_OK",
            text=top_p["Ocup_Media_Min"].round(1),
            color_discrete_map={True: OK_GREEN, False: ALERT_RED},
            labels={"SLA_Geral_OK": "Dentro do SLA"},
        )
        fig_p.add_hline(y=SLA_OCC_MAX, line_dash="dash", line_color=NEON_GLOW, annotation_text=f"Meta {SLA_OCC_MAX:.0f}m")
        fig_p.update_traces(texttemplate="%{text}m", textposition="outside")
        st.plotly_chart(apply_plotly_neon(fig_p, "Top 20 Placas por Ocupação Média (Unificado)", "Placa", "Ocupação (min)", True), use_container_width=True)
        st.dataframe(plate_tbl.round(1), use_container_width=True, hide_index=True)
        st.download_button("⬇️ Exportar Resumo por Placa (CSV)", plate_tbl.to_csv(index=False).encode("utf-8-sig"), "resumo_por_placa.csv", "text/csv")

with tab3:
    if not wait_f.empty:
        wait_view = wait_f.copy()
        wait_view["Status SLA"] = np.where(wait_view["Wait Min"] <= SLA_WAIT_MAX, "Dentro da Meta (≤ 40m)", "Acima da Meta (> 40m)")
        fig_w = px.histogram(
            wait_view,
            x="Wait Min",
            color="Status SLA",
            nbins=30,
            color_discrete_map={"Dentro da Meta (≤ 40m)": OK_GREEN, "Acima da Meta (> 40m)": ALERT_RED},
        )
        fig_w.add_vline(x=SLA_WAIT_MAX, line_dash="dash", line_color=NEON_GLOW, annotation_text=f"Meta {SLA_WAIT_MAX:.0f}m")
        st.plotly_chart(apply_plotly_neon(fig_w, "Distribuição de Espera do Motorista (Meta: 40 min)", "Espera (min)", "Veículos"), use_container_width=True)
        st.dataframe(wait_view.head(500), use_container_width=True, hide_index=True)
    else:
        st.info("Sem dados de espera no filtro atual.")

with tab4:
    analistas = df_f[df_f["Op_Category"] == "Analista (@shopee.com)"]
    if not analistas.empty:
        st.dataframe(pd.crosstab(analistas["Operator"], analistas["Action"], margins=True, margins_name="Total"), use_container_width=True)
    else:
        st.info("Sem intervenções de analistas no filtro atual.")
    if not occ_f.empty:
        st.download_button("⬇️ Exportar Ciclos Filtrados (CSV)", occ_f.to_csv(index=False).encode("utf-8-sig"), "ciclos_neon_sla.csv", "text/csv")
