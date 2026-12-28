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

PLATE_REGEX = re.compile(r"^[A-Z]{3}[0-9][A-Z0-9][0-9]{2}$")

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
        <h1>🔥 SPX DockLog + QueueList — Controle Neon Hora a Hora</h1>
        <p>ZIP completo compilado • Check-in + ID/Nome/Placa • Mesas abertas em ordem crescente • Metas: <b>≤ 3m vazia</b> • <b>≤ 10m ocupada</b> • <b>≤ 40m espera</b></p>
    </div>
    """,
    unsafe_allow_html=True,
)


# =========================================================
# 2. ORDENAÇÃO, NORMALIZAÇÃO E LEITURA
# =========================================================
def dock_sort_key(name: str):
    s = str(name).strip()
    m = re.search(r"(\d+)", s)
    return (0, int(m.group(1)), s) if m else (1, 0, s)


def sort_docks_asc(values) -> list[str]:
    return sorted(
        {str(v).strip() for v in values if pd.notna(v) and str(v).strip()},
        key=dock_sort_key,
    )


def normalize_plate(value) -> str | None:
    if pd.isna(value):
        return None
    cleaned = re.sub(r"[^A-Z0-9]", "", str(value).upper().strip())
    if not cleaned or cleaned in {"NAN", "NONE", "NULL", "0", "NA"}:
        return None
    return cleaned if PLATE_REGEX.match(cleaned) else None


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


def resolve_checkin_series(q: pd.DataFrame) -> pd.Series:
    for col in q.columns:
        cl = col.strip().lower()
        if "check" in cl and ("in" in cl or "time" in cl):
            parsed = pd.to_datetime(q[col], errors="coerce")
            if parsed.notna().any():
                return parsed
    if "Add to Queue Time" in q.columns:
        return pd.to_datetime(q["Add to Queue Time"], errors="coerce")
    return pd.Series(pd.NaT, index=q.index)


def enrich_queue_driver_columns(q: pd.DataFrame) -> pd.DataFrame:
    q = q.copy()
    plate_col = "Vehicle Number" if "Vehicle Number" in q.columns else q.columns[min(2, len(q.columns) - 1)]
    driver_id_col = "Driver ID" if "Driver ID" in q.columns else q.columns[min(10, len(q.columns) - 1)]
    driver_name_col = "Driver Name" if "Driver Name" in q.columns else q.columns[min(11, len(q.columns) - 1)]

    q["Placa"] = q[plate_col].apply(normalize_plate)
    q["Driver_ID"] = q[driver_id_col].astype(str).str.strip()
    q["Driver_Name"] = q[driver_name_col].astype(str).str.strip()
    q["CheckIn_Time"] = resolve_checkin_series(q)
    q["Date"] = q["CheckIn_Time"].dt.date
    q["Hour"] = q["CheckIn_Time"].dt.hour
    q["Motorista_Chave"] = (
        q["Driver_ID"].fillna("")
        + " | "
        + q["Driver_Name"].fillna("")
        + " | "
        + q["Placa"].fillna("SEM_PLACA")
    )
    if "Status_Operacional" not in q.columns:
        q["Status_Operacional"] = (
            q["Status"].apply(normalize_queue_status)
            if "Status" in q.columns
            else "Desconhecido"
        )
    return q


@st.cache_data(show_spinner="Compilando todos os CSVs do ZIP...")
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


@st.cache_data(show_spinner="Lendo e consolidando QueueList...")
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
    q = enrich_queue_driver_columns(q)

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

    return q.drop_duplicates(subset=[c for c in q.columns if c != "CheckIn_Time"]).reset_index(drop=True)


# =========================================================
# 3. COMPILAÇÃO, MESAS ABERTAS, CRUZAMENTO E RESUMOS
# =========================================================
@st.cache_data(show_spinner="Calculando mesas abertas, ciclos e cruzamento...")
def compute_all_metrics(df: pd.DataFrame, queue_df: pd.DataFrame):
    dock_df = df[df["Dock Name"].notna()].copy()
    occ_rows, idle_rows, dock_state_rows = [], [], []

    for dock, g in dock_df.groupby("Dock Name"):
        g = g.sort_values(["dt", "orig_idx"], ascending=[True, False])
        opened_ever = (g["Action"] == "Activate").any()
        if not opened_ever:
            continue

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
                current_occ = None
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
                "Foi_Aberta": True,
                "Ativa_No_Fim": bool(is_active),
                "Elegivel_Aberta_Ativa": bool(is_active),
                "Ultima_Acao": g.iloc[-1]["Action"],
                "Ultima_Atualizacao": g.iloc[-1]["dt"],
            }
        )

    dock_state_df = pd.DataFrame(dock_state_rows)
    if not dock_state_df.empty:
        dock_state_df = dock_state_df.sort_values("Dock Name", key=lambda s: s.map(dock_sort_key)).reset_index(drop=True)

    occ_df = pd.DataFrame(occ_rows)
    idle_df = pd.DataFrame(idle_rows)

    journey_df = pd.DataFrame()
    driver_hist_df = pd.DataFrame()
    if not queue_df.empty:
        q = enrich_queue_driver_columns(queue_df)
        occ_sub = (
            occ_df[["Placa", "Queue", "Dock Name", "Occupy Time", "Release Time", "Duration Min"]]
            .copy()
            if not occ_df.empty
            else pd.DataFrame(columns=["Placa", "Queue", "Dock Name", "Occupy Time", "Release Time", "Duration Min"])
        )
        merged = q.merge(
            occ_sub,
            left_on=["Placa", "Queue Number"],
            right_on=["Placa", "Queue"],
            how="left",
        )
        merged["Espera_CheckIn_Encoste_Min"] = (
            (merged["Occupy Time"] - merged["CheckIn_Time"]).dt.total_seconds() / 60.0
        ).where(lambda s: (s >= 0) & (s <= 480))
        merged["Ciclo_Total_CheckIn_Fim_Min"] = (
            (merged["Release Time"] - merged["CheckIn_Time"]).dt.total_seconds() / 60.0
        ).where(lambda s: (s >= 0) & (s <= 720))
        merged["Espera_SLA_Min"] = merged["Espera_CheckIn_Encoste_Min"].fillna(merged["Queue_Wait_Min"])
        merged["Pareado_DockLog"] = merged["Occupy Time"].notna()
        journey_df = merged

        driver_hist_df = merged.groupby(
            ["Driver_ID", "Driver_Name", "Placa", "Motorista_Chave"], as_index=False
        ).agg(
            Viagens_Fila=("Queue Number", "nunique"),
            Status_Atual=("Status_Operacional", "last"),
            Primeiro_CheckIn=("CheckIn_Time", "min"),
            Mesas=("Dock Name", lambda s: ", ".join(sort_docks_asc(s.dropna()))),
            Ciclos_DockLog=("Duration Min", "count"),
            Ocup_Media_Min=("Duration Min", "mean"),
            Espera_CheckIn_Encoste_Min=("Espera_CheckIn_Encoste_Min", "mean"),
            Ciclo_Total_CheckIn_Fim_Min=("Ciclo_Total_CheckIn_Fim_Min", "mean"),
            Estouro_40m=("Espera_CheckIn_Encoste_Min", lambda s: int((s > SLA_WAIT_MAX).sum())),
        )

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
                "Mesas": ", ".join(sort_docks_asc(p_occ["Dock Name"].dropna())) if not p_occ.empty else "",
                "Ciclos": int(len(p_occ)),
                "Ocup_Media_Min": float(p_occ["Duration Min"].mean()) if not p_occ.empty else np.nan,
                "Estouro_Ocup_10m": int((p_occ["Duration Min"] > SLA_OCC_MAX).sum()) if not p_occ.empty else 0,
                "Status_QueueList": p_j["Status_Operacional"].iloc[-1] if not p_j.empty else "Sem registro na fila",
                "Espera_Media_Min": float(p_j["Espera_SLA_Min"].mean()) if not p_j.empty and p_j["Espera_SLA_Min"].notna().any() else np.nan,
                "Estouro_Espera_40m": int((p_j["Espera_SLA_Min"] > SLA_WAIT_MAX).sum()) if not p_j.empty and p_j["Espera_SLA_Min"].notna().any() else 0,
            }
        )
    master_plates_df = pd.DataFrame(master_rows)

    return dock_state_df, occ_df, idle_df, journey_df, driver_hist_df, master_plates_df


def build_hourly_management_report(queue_df: pd.DataFrame, occ_df: pd.DataFrame, idle_df: pd.DataFrame) -> pd.DataFrame:
    if queue_df.empty and occ_df.empty:
        return pd.DataFrame()

    if not queue_df.empty:
        q = enrich_queue_driver_columns(queue_df)
        occ_sub = (
            occ_df[["Placa", "Queue", "Dock Name", "Occupy Time", "Release Time", "Duration Min"]]
            .copy()
            if not occ_df.empty
            else pd.DataFrame(columns=["Placa", "Queue", "Dock Name", "Occupy Time", "Release Time", "Duration Min"])
        )
        merged = q.merge(occ_sub, left_on=["Placa", "Queue Number"], right_on=["Placa", "Queue"], how="left")
        merged["Espera_CheckIn_Encoste_Min"] = (
            (merged["Occupy Time"] - merged["CheckIn_Time"]).dt.total_seconds() / 60.0
        ).where(lambda s: (s >= 0) & (s <= 480))

        hr_q = q.groupby("Hour", dropna=True).agg(
            CheckIns_Unicos=("Placa", "nunique"),
            Motoristas_Unicos=("Driver_ID", "nunique"),
            Viagens=("Queue Number", "count"),
            HV_Qtd=("HV", lambda s: int((s.astype(str).str.upper() == "Y").sum())) if "HV" in q.columns else ("Placa", "count"),
            Devolucao_Qtd=("Return", lambda s: int((s.astype(str).str.upper() == "Y").sum())) if "Return" in q.columns else ("Placa", "count"),
        )
        hr_w = merged.groupby("Hour", dropna=True).agg(
            Pareados_DockLog=("Occupy Time", "count"),
            Espera_Media_Min=("Espera_CheckIn_Encoste_Min", "mean"),
            Estouro_Espera_40m=("Espera_CheckIn_Encoste_Min", lambda s: int((s > SLA_WAIT_MAX).sum())),
        )
    else:
        hr_q = pd.DataFrame()
        hr_w = pd.DataFrame()

    hr_o = (
        occ_df.groupby(occ_df["Occupy Time"].dt.hour).agg(
            Ciclos_Ocup=("Duration Min", "count"),
            Ocup_Media_Min=("Duration Min", "mean"),
            SLA_Ocup_Pct=("Duration Min", lambda s: float((s <= SLA_OCC_MAX).mean() * 100)),
        )
        if not occ_df.empty else pd.DataFrame()
    )
    hr_i = (
        idle_df.groupby("Hour").agg(
            Ocios_Media_Min=("Idle Min", "mean"),
            SLA_Ocios_Pct=("Idle Min", lambda s: float((s <= SLA_IDLE_MAX).mean() * 100)),
        )
        if not idle_df.empty else pd.DataFrame()
    )

    parts = [p for p in (hr_q, hr_w, hr_o, hr_i) if not p.empty]
    out = pd.concat(parts, axis=1).reset_index().rename(columns={"index": "Hora", "Hour": "Hora"})
    out = out.sort_values("Hora").reset_index(drop=True)
    if "CheckIns_Unicos" in out.columns and "Ciclos_Ocup" in out.columns:
        out["Saldo_Fila_Acum"] = (out["CheckIns_Unicos"].fillna(0) - out["Ciclos_Ocup"].fillna(0)).cumsum()
    return out


def build_executive_summary(df_all, queue_all, occ_all, idle_all, master_plates, dock_state_df) -> dict:
    files_count = int(df_all["_source_file"].nunique()) if "_source_file" in df_all.columns else 1
    periodo = (
        f"{df_all['dt'].min().strftime('%d/%m %H:%M')} → {df_all['dt'].max().strftime('%d/%m %H:%M')}"
        if not df_all.empty else "N/A"
    )
    matched = int((master_plates["Origem_Bases"] == "DockLog + QueueList").sum()) if not master_plates.empty else 0
    return {
        "Arquivos_ZIP": files_count,
        "Periodo": periodo,
        "Mesas_Abertas": int(len(dock_state_df)),
        "Mesas_Ativas_Fim": int(dock_state_df["Ativa_No_Fim"].sum()) if not dock_state_df.empty else 0,
        "Linhas_DockLog": int(len(df_all)),
        "Linhas_QueueList": int(len(queue_all)),
        "Placas_Unicas": int(len(master_plates)),
        "Placas_Cruzadas": matched,
        "Ciclos_Ocupacao": int(len(occ_all)),
        "Ocup_Media_Min": round(float(occ_all["Duration Min"].mean()), 2) if not occ_all.empty else 0.0,
        "SLA_Ocup_Pct": round(float((occ_all["Duration Min"] <= SLA_OCC_MAX).mean() * 100), 1) if not occ_all.empty else 0.0,
        "Idle_Media_Min": round(float(idle_all["Idle Min"].mean()), 2) if not idle_all.empty else 0.0,
        "SLA_Idle_Pct": round(float((idle_all["Idle Min"] <= SLA_IDLE_MAX).mean() * 100), 1) if not idle_all.empty else 0.0,
    }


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
    queue_uploads = st.file_uploader("2. QueueList (Check-in / Fila)", type=["csv", "xlsx", "xls", "zip"], accept_multiple_files=True)

if not zip_uploads:
    st.info("Envie o **.zip** com os CSVs do `DockLog` e, se desejar, o **`QueueList_*.csv`** na barra lateral.")
    st.stop()

df = load_docklog_zip([(f.name, f.getvalue()) for f in zip_uploads])
if df.empty or "Action" not in df.columns or "Dock Name" not in df.columns:
    st.error("CSV do DockLog inválido: verifique `Update Time`, `Operator`, `Dock Name` e `Action`.")
    st.stop()

queue_df = load_queue_list([(f.name, f.getvalue()) for f in queue_uploads]) if queue_uploads else pd.DataFrame()
dock_state_df, occ_df, idle_df, journey_df, driver_hist_df, master_plates_df = compute_all_metrics(df, queue_df)

summary = build_executive_summary(df, queue_df, occ_df, idle_df, master_plates_df, dock_state_df)
with st.expander("📌 Histórico Resumido Consolidado (ZIP Completo + QueueList)", expanded=True):
    st.dataframe(pd.DataFrame([summary]), use_container_width=True, hide_index=True)
    st.download_button(
        "⬇️ Exportar Resumo Executivo (CSV)",
        pd.DataFrame([summary]).to_csv(index=False).encode("utf-8-sig"),
        "resumo_executivo_operacao.csv",
        "text/csv",
    )

with st.sidebar:
    st.divider()
    st.markdown(f"<h3 style='color:{NEON_GLOW};'>🎛️ Filtros (Lista Suspensa)</h3>", unsafe_allow_html=True)

    dock_mode = st.selectbox(
        "Estado da Mesa",
        ["Abertas na operação (Activate)", "Abertas e ativas no fim"],
        index=0,
    )
    if dock_mode == "Abertas e ativas no fim" and not dock_state_df.empty:
        eligible_docks = sort_docks_asc(dock_state_df[dock_state_df["Ativa_No_Fim"]]["Dock Name"])
    elif not dock_state_df.empty:
        eligible_docks = sort_docks_asc(dock_state_df["Dock Name"])
    else:
        eligible_docks = []

    sel_dock = st.selectbox("Mesa / Bancada", ["Todas (abertas)"] + eligible_docks, index=0)
    sel_date = st.selectbox("Data", ["Todas"] + [str(d) for d in sorted(df["Date"].unique())], index=0)
    sel_hour = st.selectbox("Hora", ["Todas"] + [f"{h:02d}h" for h in range(24)], index=0)

    bands = ["Todos", "Dentro do SLA", "Estouro SLA", "0 - 5 min", "5 - 10 min", "10 - 20 min", "> 20 min"]
    sel_occ_band = st.selectbox("Tempo de Ocupação", bands, index=0)
    sel_idle_band = st.selectbox("Tempo de Ociosidade", bands, index=0)

    drivers_opt = ["Todos"] + (sorted(driver_hist_df["Motorista_Chave"].dropna().unique()) if not driver_hist_df.empty else [])
    sel_driver = st.selectbox("Motorista (ID | Nome | Placa)", drivers_opt, index=0)

    plates_opt = ["Todas"] + (sorted(master_plates_df["Placa"].dropna().unique()) if not master_plates_df.empty else [])
    sel_plate = st.selectbox("Placa do Motorista (Unificada)", plates_opt, index=0)
    sel_src = st.selectbox("Origem da Placa", ["Todas", "DockLog + QueueList", "Apenas DockLog", "Apenas QueueList"], index=0)
    sel_cat = st.selectbox("Perfil do Operador", ["Todos"] + sorted(df["Op_Category"].unique()), index=0)

    if not journey_df.empty:
        sel_status = st.selectbox("Status na Fila (QueueList)", ["Todos"] + sorted(journey_df["Status_Operacional"].dropna().unique()), index=0)
    else:
        sel_status = "Todos"

# Aplicação dos filtros
valid_plates = set(master_plates_df["Placa"]) if not master_plates_df.empty else set()
if sel_src != "Todas" and not master_plates_df.empty:
    valid_plates = set(master_plates_df[master_plates_df["Origem_Bases"] == sel_src]["Placa"])

driver_plate_filter = None
if sel_driver != "Todos" and not driver_hist_df.empty:
    matched_plates = driver_hist_df.loc[driver_hist_df["Motorista_Chave"] == sel_driver, "Placa"].dropna().unique()
    driver_plate_filter = set(matched_plates)

occ_f = occ_df.copy()
if not occ_f.empty:
    occ_f = occ_f[occ_f["Dock Name"].isin(eligible_docks)]
    if sel_dock != "Todas (abertas)":
        occ_f = occ_f[occ_f["Dock Name"] == sel_dock]
    if sel_date != "Todas":
        occ_f = occ_f[occ_f["Date"].astype(str) == sel_date]
    if sel_hour != "Todas":
        occ_f = occ_f[occ_f["Hour"] == int(sel_hour[:2])]
    if driver_plate_filter is not None:
        occ_f = occ_f[occ_f["Placa"].isin(driver_plate_filter)]
    if sel_plate != "Todas":
        occ_f = occ_f[occ_f["Placa"] == sel_plate]
    elif sel_src != "Todas":
        occ_f = occ_f[occ_f["Placa"].isin(valid_plates)]
    occ_f = occ_f[apply_band_filter(occ_f["Duration Min"], sel_occ_band, SLA_OCC_MAX)]

idle_f = idle_df.copy()
if not idle_f.empty:
    idle_f = idle_f[idle_f["Dock Name"].isin(eligible_docks)]
    if sel_dock != "Todas (abertas)":
        idle_f = idle_f[idle_f["Dock Name"] == sel_dock]
    if sel_date != "Todas":
        idle_f = idle_f[idle_f["Date"].astype(str) == sel_date]
    if sel_hour != "Todas":
        idle_f = idle_f[idle_f["Hour"] == int(sel_hour[:2])]
    if sel_plate != "Todas":
        idle_f = idle_f[(idle_f["Placa"] == sel_plate) | (idle_f["Placa_Anterior"] == sel_plate)]
    idle_f = idle_f[apply_band_filter(idle_f["Idle Min"], sel_idle_band, SLA_IDLE_MAX)]

journey_f = journey_df.copy()
if not journey_f.empty:
    if sel_date != "Todas":
        journey_f = journey_f[journey_f["Date"].astype(str) == sel_date]
    if sel_hour != "Todas":
        journey_f = journey_f[journey_f["Hour"] == int(sel_hour[:2])]
    if sel_driver != "Todos":
        journey_f = journey_f[journey_f["Motorista_Chave"] == sel_driver]
    if sel_plate != "Todas":
        journey_f = journey_f[journey_f["Placa"] == sel_plate]
    elif sel_src != "Todas":
        journey_f = journey_f[journey_f["Placa"].isin(valid_plates)]
    if sel_status != "Todos":
        journey_f = journey_f[journey_f["Status_Operacional"] == sel_status]

df_f = df.copy()
df_f = df_f[df_f["Dock Name"].isna() | df_f["Dock Name"].isin(eligible_docks)]
if sel_dock != "Todas (abertas)":
    df_f = df_f[df_f["Dock Name"] == sel_dock]
if sel_date != "Todas":
    df_f = df_f[df_f["Date"].astype(str) == sel_date]
if sel_hour != "Todas":
    df_f = df_f[df_f["Hour"] == int(sel_hour[:2])]
if sel_plate != "Todas":
    df_f = df_f[df_f["Placa"] == sel_plate]
if sel_cat != "Todos":
    df_f = df_f[df_f["Op_Category"] == sel_cat]

plates_f = master_plates_df.copy()
if not plates_f.empty:
    if sel_src != "Todas":
        plates_f = plates_f[plates_f["Origem_Bases"] == sel_src]
    if driver_plate_filter is not None:
        plates_f = plates_f[plates_f["Placa"].isin(driver_plate_filter)]
    if sel_plate != "Todas":
        plates_f = plates_f[plates_f["Placa"] == sel_plate]

drivers_f = driver_hist_df.copy()
if not drivers_f.empty:
    if sel_driver != "Todos":
        drivers_f = drivers_f[drivers_f["Motorista_Chave"] == sel_driver]
    if sel_plate != "Todas":
        drivers_f = drivers_f[drivers_f["Placa"] == sel_plate]


# =========================================================
# 5. KPIs, 3 POSITIVOS E 3 NEGATIVOS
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
kpi_box(c3, "Espera Check-in (Meta ≤ 40m)", f"{avg_wait:.1f} min", f"SLA: {sla_wait_pct:.1f}%", "ok" if avg_wait <= SLA_WAIT_MAX else "alert")
kpi_box(c4, "Placas Únicas (Sem Duplicar)", f"{len(plates_f)}", f"{len(eligible_docks)} mesas abertas", "")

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
        neg.append("<b>Sem dados de espera pareados:</b> verifique o envio do QueueList no recorte.")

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
# 6. ABAS ANALÍTICAS, AUDITORIA E EXPORTAÇÃO GERENCIAL
# =========================================================
tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs([
    "📊 Mesas vs. SLA",
    "🔍 Detalhe Ocupação & Ociosidade",
    "🚚 Motoristas & Placas",
    "⏳ Fila & Status (QueueList)",
    "👤 Intervenções Manuais",
    "📤 Resumo Gerencial Hora a Hora",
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
        dock_tbl = dock_tbl.reset_index()
        dock_tbl = dock_tbl.sort_values("Dock Name", key=lambda s: s.map(dock_sort_key)).reset_index(drop=True)
        dock_order = dock_tbl["Dock Name"].tolist()

        fig_occ = px.bar(
            dock_tbl, x="Dock Name", y="Ocup_Media", text=dock_tbl["Ocup_Media"].round(1),
            color_discrete_sequence=[NEON_ORANGE], category_orders={"Dock Name": dock_order},
        )
        fig_occ.add_hline(y=SLA_OCC_MAX, line_dash="dash", line_color=ALERT_RED, annotation_text="Meta 10m")
        fig_occ.update_traces(texttemplate="%{text}m", textposition="outside")
        st.plotly_chart(apply_plotly_neon(fig_occ, "Tempo Médio de Ocupação por Mesa (Ordem Crescente)", "Mesa", "Minutos", True), use_container_width=True)

        if "Ocios_Media" in dock_tbl.columns:
            fig_idle = px.bar(
                dock_tbl, x="Dock Name", y="Ocios_Media", text=dock_tbl["Ocios_Media"].round(1),
                color_discrete_sequence=[CYAN_ACCENT], category_orders={"Dock Name": dock_order},
            )
            fig_idle.add_hline(y=SLA_IDLE_MAX, line_dash="dash", line_color=ALERT_RED, annotation_text="Meta 3m")
            fig_idle.update_traces(texttemplate="%{text}m", textposition="outside")
            st.plotly_chart(apply_plotly_neon(fig_idle, "Tempo Médio de Ociosidade por Mesa (Ordem Crescente)", "Mesa", "Minutos", True), use_container_width=True)

        st.dataframe(dock_tbl.round(1), use_container_width=True, hide_index=True)

with tab2:
    st.markdown("### Auditoria de Ocupação de Bancada (`Occupy` → `Release`)")
    if not occ_f.empty:
        occ_audit = occ_f.copy()
        occ_audit["SLA_Ocup_OK"] = np.where(occ_audit["Duration Min"] <= SLA_OCC_MAX, "OK", "ESTOURO")
        cols_occ = [
            c for c in [
                "Date", "Dock Name", "Placa", "Queue", "Occupy Time", "Release Time",
                "Duration Min", "SLA_Ocup_OK", "Occupy Op", "Release Op", "Release Cat",
            ] if c in occ_audit.columns
        ]
        st.dataframe(occ_audit[cols_occ].sort_values("Occupy Time", ascending=False).round(2), use_container_width=True, hide_index=True)
        st.download_button(
            "⬇️ Baixar Prova de Ocupação (CSV)",
            occ_audit[cols_occ].to_csv(index=False).encode("utf-8-sig"),
            "auditoria_ocupacao_bancadas.csv",
            "text/csv",
        )
    else:
        st.info("Sem registros de ocupação para o filtro atual.")

    st.divider()
    st.markdown("### Auditoria de Ociosidade de Bancada (Tempo Vazia entre Eventos)")
    if not idle_f.empty:
        idle_audit = idle_f.copy()
        idle_audit["SLA_Ocios_OK"] = np.where(idle_audit["Idle Min"] <= SLA_IDLE_MAX, "OK", "ESTOURO")
        cols_idle = [
            c for c in [
                "Date", "Dock Name", "Prev Event", "Placa_Anterior", "Placa",
                "Idle Min", "SLA_Ocios_OK", "Operator",
            ] if c in idle_audit.columns
        ]
        st.dataframe(idle_audit[cols_idle].sort_values("Idle Min", ascending=False).round(2), use_container_width=True, hide_index=True)
        st.download_button(
            "⬇️ Baixar Prova de Ociosidade (CSV)",
            idle_audit[cols_idle].to_csv(index=False).encode("utf-8-sig"),
            "auditoria_ociosidade_bancadas.csv",
            "text/csv",
        )
    else:
        st.info("Sem registros de ociosidade para o filtro atual.")

with tab3:
    if not drivers_f.empty:
        st.markdown("### Histórico por Motorista (ID • Nome • Placa)")
        st.dataframe(drivers_f.round(1), use_container_width=True, hide_index=True)
        st.download_button(
            "⬇️ Exportar Motoristas ID/Nome/Placa (CSV)",
            drivers_f.to_csv(index=False).encode("utf-8-sig"),
            "historico_motoristas_checkin.csv",
            "text/csv",
        )
        st.divider()
    if not plates_f.empty:
        src_counts = plates_f["Origem_Bases"].value_counts().reset_index()
        src_counts.columns = ["Origem", "Placas Únicas"]
        fig_src = px.bar(src_counts, x="Origem", y="Placas Únicas", text="Placas Únicas", color="Origem", color_discrete_sequence=[NEON_ORANGE, CYAN_ACCENT, AMBER_WARN])
        fig_src.update_traces(textposition="outside")
        st.plotly_chart(apply_plotly_neon(fig_src, "Placas Únicas por Origem (Sem Contagem Dupla)", "Origem", "Placas"), use_container_width=True)
        st.dataframe(plates_f.round(1), use_container_width=True, hide_index=True)

with tab4:
    if not journey_f.empty:
        st_counts = journey_f["Status_Operacional"].value_counts().reset_index()
        st_counts.columns = ["Status", "Veículos"]
        fig_st = px.bar(
            st_counts, x="Status", y="Veículos", text="Veículos", color="Status",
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
                "Queue Number", "Driver_ID", "Driver_Name", "Placa", "Agency", "Status_Operacional",
                "Dock Name", "CheckIn_Time", "Occupy Time", "Release Time",
                "Espera_CheckIn_Encoste_Min", "Ciclo_Total_CheckIn_Fim_Min", "Pareado_DockLog",
            ] if c in journey_f.columns
        ]
        st.dataframe(journey_f[cols_show].round(1).head(500), use_container_width=True, hide_index=True)
    else:
        st.info("Envie o QueueList para monitorar check-in, status vivos e gargalos.")

with tab5:
    analistas = df_f[df_f["Op_Category"] == "Analista (@shopee.com)"]
    if not analistas.empty:
        st.dataframe(pd.crosstab(analistas["Operator"], analistas["Action"], margins=True, margins_name="Total"), use_container_width=True)
    else:
        st.info("Sem intervenções de analistas no filtro atual.")
    if not occ_f.empty:
        st.download_button("⬇️ Exportar Ciclos Filtrados (CSV)", occ_f.to_csv(index=False).encode("utf-8-sig"), "ciclos_neon_sla.csv", "text/csv")

with tab6:
    st.markdown("### 📤 Resumo Gerencial Hora a Hora (Exportação para Gestão)")
    hourly_df = build_hourly_management_report(queue_df, occ_df, idle_df)
    if not hourly_df.empty:
        if "CheckIns_Unicos" in hourly_df.columns:
            fig_h = px.bar(
                hourly_df, x="Hora", y="CheckIns_Unicos", text="CheckIns_Unicos",
                color_discrete_sequence=[NEON_ORANGE],
            )
            fig_h.update_traces(textposition="outside")
            st.plotly_chart(apply_plotly_neon(fig_h, "Check-ins Únicos por Hora", "Hora", "Placas"), use_container_width=True)

        if "Espera_Media_Min" in hourly_df.columns:
            fig_w = px.line(
                hourly_df, x="Hora", y="Espera_Media_Min", markers=True,
                color_discrete_sequence=[CYAN_ACCENT],
            )
            fig_w.add_hline(y=SLA_WAIT_MAX, line_dash="dash", line_color=ALERT_RED, annotation_text="Meta 40m")
            st.plotly_chart(apply_plotly_neon(fig_w, "Espera Média Check-in → Encoste por Hora", "Hora", "Minutos"), use_container_width=True)

        c1, c2, c3 = st.columns(3)
        c1.download_button(
            "⬇️ Resumo Hora a Hora (CSV)",
            hourly_df.round(2).to_csv(index=False).encode("utf-8-sig"),
            "resumo_gerencial_hora_a_hora.csv",
            "text/csv",
        )
        c2.download_button(
            "⬇️ Histórico Motoristas (CSV)",
            driver_hist_df.round(2).to_csv(index=False).encode("utf-8-sig"),
            "historico_motoristas_checkin.csv",
            "text/csv",
        )
        html_report = (
            "<h2>Resumo Gerencial SPX — Hora a Hora</h2>"
            + hourly_df.round(1).to_html(index=False)
            + "<h3>Top Estouro de Espera (> 40m)</h3>"
            + (driver_hist_df.sort_values("Estouro_40m", ascending=False).head(25).round(1).to_html(index=False) if not driver_hist_df.empty else "")
        )
        c3.download_button(
            "⬇️ Relatório Executivo (HTML p/ PDF)",
            html_report.encode("utf-8"),
            "relatorio_executivo_gestao.html",
            "text/html",
        )
        st.dataframe(hourly_df.round(1), use_container_width=True, hide_index=True)
    else:
        st.info("Envie os arquivos para gerar o resumo gerencial hora a hora.")
