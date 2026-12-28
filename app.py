import io
import zipfile
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

# =========================================================
# 1. CONFIGURAÇÃO DA PÁGINA E ESTILO VISUAL SHOPEE
# =========================================================
st.set_page_config(
    page_title="SPX DockLog Analytics | Painel de Filas",
    page_icon="🟠",
    layout="wide",
    initial_sidebar_state="expanded",
)

SHOPEE_ORANGE = "#EE4D2D"
SHOPEE_DARK = "#D03B1D"
SHOPEE_LIGHT = "#FFF5F1"
TEXT_DARK = "#222222"

st.markdown(
    f"""
    <style>
        .stApp {{
            background-color: #F5F5F5;
            font-family: 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
        }}
        .shopee-header {{
            background: linear-gradient(90deg, {SHOPEE_ORANGE} 0%, #FF7337 100%);
            padding: 20px 28px;
            border-radius: 12px;
            color: white;
            margin-bottom: 20px;
            box-shadow: 0 4px 12px rgba(238, 77, 45, 0.25);
        }}
        .shopee-header h1 {{
            margin: 0;
            font-size: 26px;
            font-weight: 700;
            color: white;
        }}
        .shopee-header p {{
            margin: 4px 0 0 0;
            font-size: 14px;
            opacity: 0.92;
        }}
        .kpi-card {{
            background: white;
            border-top: 4px solid {SHOPEE_ORANGE};
            border-radius: 10px;
            padding: 16px 18px;
            box-shadow: 0 2px 6px rgba(0,0,0,0.06);
            margin-bottom: 12px;
        }}
        .kpi-label {{
            font-size: 12px;
            font-weight: 600;
            color: #666;
            text-transform: uppercase;
            letter-spacing: 0.4px;
        }}
        .kpi-value {{
            font-size: 26px;
            font-weight: 800;
            color: {TEXT_DARK};
            margin-top: 4px;
        }}
        .kpi-sub {{
            font-size: 12px;
            color: #888;
            margin-top: 2px;
        }}
        .insight-pos {{
            background: #EDF9F0;
            border-left: 5px solid #1E9E49;
            padding: 14px 16px;
            border-radius: 8px;
            margin-bottom: 10px;
            color: #164A27;
            font-size: 14px;
        }}
        .insight-neg {{
            background: #FFF1F0;
            border-left: 5px solid #D93025;
            padding: 14px 16px;
            border-radius: 8px;
            margin-bottom: 10px;
            color: #6E1712;
            font-size: 14px;
        }}
        div[data-testid="stSidebar"] {{
            background-color: #FFFFFF;
            border-right: 1px solid #EAEAEA;
        }}
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    """
    <div class="shopee-header">
        <h1>🟠 SPX DockLog Analytics — Gestão Inteligente de Filas e Bancadas</h1>
        <p>Importe sua pasta .ZIP (com arquivos Excel/CSV) para analisar tempos de ocupação, ociosidade, intervenções manuais e gargalos operacionais.</p>
    </div>
    """,
    unsafe_allow_html=True,
)


# =========================================================
# 2. LEITURA DE ZIP / EXCEL / CSV E TRATAMENTO DOS DADOS
# =========================================================
def read_single_buffer(filename: str, content: bytes) -> pd.DataFrame | None:
    lower = filename.lower()
    if lower.startswith("__macosx") or "/." in lower:
        return None
    try:
        if lower.endswith(".csv"):
            return pd.read_csv(io.BytesIO(content), encoding="utf-8-sig", low_memory=False)
        elif lower.endswith((".xlsx", ".xls")):
            return pd.read_excel(io.BytesIO(content))
    except Exception:
        try:
            return pd.read_csv(io.BytesIO(content), encoding="latin1", sep=None, engine="python")
        except Exception:
            return None
    return None


@st.cache_data(show_spinner="Lendo e consolidando arquivos...")
def load_uploaded_files(files_payload: list[tuple[str, bytes]]) -> pd.DataFrame:
    dfs = []
    for fname, raw_bytes in files_payload:
        if fname.lower().endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                for member in sorted(zf.namelist()):
                    if not member.endswith("/"):
                        sub_df = read_single_buffer(member, zf.read(member))
                        if sub_df is not None and not sub_df.empty:
                            sub_df["_source_file"] = member
                            dfs.append(sub_df)
        else:
            sub_df = read_single_buffer(fname, raw_bytes)
            if sub_df is not None and not sub_df.empty:
                sub_df["_source_file"] = fname
                dfs.append(sub_df)

    if not dfs:
        return pd.DataFrame()

    df = pd.concat(dfs, ignore_index=True)
    df.columns = [str(c).strip() for c in df.columns]

    # Remoção de duplicatas exatas mantendo ordem
    dedup_cols = [c for c in df.columns if c != "_source_file"]
    df = df.drop_duplicates(subset=dedup_cols).reset_index(drop=True)

    # Conversão de datas e ordenação cronológica preservando sequência original
    df["dt"] = pd.to_datetime(df["Update Time"], errors="coerce")
    df = df.dropna(subset=["dt"]).copy()
    df["orig_idx"] = np.arange(len(df))
    df = df.sort_values(["dt", "orig_idx"], ascending=[True, False]).reset_index(drop=True)

    df["Date"] = df["dt"].dt.date
    df["Hour"] = df["dt"].dt.hour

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
        if s.startswith("["):
            return "Funcionário/Ops ([ops])"
        return "Motorista / App"

    df["Op_Category"] = df["Operator"].apply(classify_operator)
    return df


@st.cache_data(show_spinner="Calculando ciclos de ocupação, ociosidade e fila...")
def compute_operational_metrics(df: pd.DataFrame):
    dock_df = df[df["Dock Name"].notna()].copy()

    occ_rows, idle_rows = [], []
    for dock, g in dock_df.groupby("Dock Name"):
        g = g.sort_values(["dt", "orig_idx"], ascending=[True, False])
        current_occ = None
        last_free_time = None
        last_free_event = None
        dock_active = True

        for _, row in g.iterrows():
            act = row["Action"]
            t = row["dt"]

            if act == "Activate":
                dock_active = True
                last_free_time = t
                last_free_event = "Activate (Abertura)"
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
                                "Operator": row["Operator"],
                            }
                        )
                current_occ = {
                    "Dock Name": dock,
                    "Date": t.date(),
                    "Hour": t.hour,
                    "Occupy Time": t,
                    "Vehicle": row.get("Occupied Vehicle Number"),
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
                        occ_rows.append(current_occ)
                    current_occ = None
                if str(row.get("Active", "")) == "Available":
                    dock_active = True
                    last_free_time = t
                    last_free_event = "Release (Troca)"
                else:
                    dock_active = False
                    last_free_time = None

    occ_df = pd.DataFrame(occ_rows)
    idle_df = pd.DataFrame(idle_rows)

    # Tempo de espera na fila (Assign -> Occupy)
    assigns = df[df["Action"] == "Assign"][
        ["dt", "Date", "Assigned Vehicle Number", "Assigned Queue Number"]
    ].dropna(subset=["Assigned Vehicle Number", "Assigned Queue Number"])
    assigns = (
        assigns.groupby(["Date", "Assigned Vehicle Number", "Assigned Queue Number"])["dt"]
        .min()
        .reset_index()
        .rename(
            columns={
                "dt": "Assign_Time",
                "Assigned Vehicle Number": "Vehicle",
                "Assigned Queue Number": "Queue",
            }
        )
    )

    occupies = df[df["Action"] == "Occupy"][
        ["dt", "Date", "Hour", "Dock Name", "Occupied Vehicle Number", "Occupied Queue Number"]
    ].dropna(subset=["Occupied Vehicle Number", "Occupied Queue Number"]).rename(
        columns={
            "dt": "Occupy_Time",
            "Occupied Vehicle Number": "Vehicle",
            "Occupied Queue Number": "Queue",
        }
    )

    wait_df = occupies.merge(assigns, on=["Date", "Vehicle", "Queue"], how="inner")
    if not wait_df.empty:
        wait_df["Wait Min"] = (wait_df["Occupy_Time"] - wait_df["Assign_Time"]).dt.total_seconds() / 60.0
        wait_df = wait_df[(wait_df["Wait Min"] >= 0) & (wait_df["Wait Min"] <= 480)]

    return occ_df, idle_df, wait_df


# =========================================================
# 3. MOTOR AUTOMÁTICO: 3 POSITIVOS E 3 NEGATIVOS
# =========================================================
def generate_top3_insights(df_f, occ_f, idle_f, wait_f):
    positivos, negativos = [], []

    if occ_f.empty:
        return ["Sem ciclos completos no filtro atual."], ["Ajuste os filtros para gerar alertas."]

    total_ciclos = len(occ_f)
    auto_rel = (occ_f["Release Cat"] == "Sistema (Automático)").sum()
    auto_pct = (auto_rel / total_ciclos) * 100
    avg_occ = occ_f["Duration Min"].mean()
    med_occ = occ_f["Duration Min"].median()
    long_occ = (occ_f["Duration Min"] > 30).sum()
    short_occ = (occ_f["Duration Min"] <= 1).sum()

    dock_stats = occ_f.groupby("Dock Name").agg(
        ciclos=("Duration Min", "count"),
        media_ocup=("Duration Min", "mean"),
    )
    if not idle_f.empty:
        dock_stats = dock_stats.join(idle_f.groupby("Dock Name")["Idle Min"].mean().rename("media_idle"))

    # --- POSITIVOS ---
    if auto_pct >= 80:
        positivos.append(
            f"<b>Alta automação nas liberações ({auto_pct:.1f}%):</b> {auto_rel} de {total_ciclos} ciclos foram encerrados automaticamente pelo sistema, reduzindo intervenção manual."
        )
    else:
        positivos.append(
            f"<b>Rastreabilidade completa ({total_ciclos} ciclos):</b> Todos os atendimentos filtrados possuem registro ponta a ponta de entrada e saída."
        )

    top_dock = dock_stats.sort_values("ciclos", ascending=False).iloc[0]
    positivos.append(
        f"<b>Destaque de produtividade ({top_dock.name}):</b> Liderou a operação com <b>{int(top_dock['ciclos'])} ciclos</b> e tempo médio de ocupação de <b>{top_dock['media_ocup']:.1f} min</b>."
    )

    if not idle_f.empty:
        best_idle = idle_f.groupby("Dock Name")["Idle Min"].mean().sort_values().head(1)
        med_idle = idle_f["Idle Min"].median()
        positivos.append(
            f"<b>Agilidade na retomada das bancadas:</b> Mediana geral de apenas <b>{med_idle:.1f} min</b> para reocupação; destaque para <b>{best_idle.index[0]}</b> ({best_idle.iloc[0]:.1f} min médios)."
        )
    else:
        positivos.append(
            f"<b>Tempo de atendimento estável:</b> Mediana de ocupação em <b>{med_occ:.1f} min</b> frente à média de {avg_occ:.1f} min."
        )

    # --- NEGATIVOS ---
    if not wait_f.empty:
        avg_wait = wait_f["Wait Min"].mean()
        max_wait = wait_f["Wait Min"].max()
        negativos.append(
            f"<b>Espera elevada na fila ({avg_wait:.1f} min médios):</b> Veículos aguardaram até <b>{max_wait:.0f} min</b> entre o <i>Assign</i> e o encoste (<i>Occupy</i>)."
        )
    else:
        negativos.append(
            f"<b>Picos de atendimento prolongado:</b> {long_occ} ciclos ultrapassaram 30 min de ocupação (máximo de {occ_f['Duration Min'].max():.0f} min)."
        )

    if not idle_f.empty and "media_idle" in dock_stats.columns and dock_stats["media_idle"].notna().any():
        worst_idle = dock_stats.dropna(subset=["media_idle"]).sort_values("media_idle", ascending=False).iloc[0]
        act_idle = idle_f[idle_f["Prev Event"].str.contains("Activate")]["Idle Min"].mean()
        extra_txt = f" Após abertura manual (<i>Activate</i>), a espera média sobe para <b>{act_idle:.1f} min</b>." if pd.notna(act_idle) else ""
        negativos.append(
            f"<b>Gargalo de ociosidade ({worst_idle.name}):</b> Média de <b>{worst_idle['media_idle']:.1f} min</b> vazia entre atendimentos.{extra_txt}"
        )
    else:
        worst_occ = dock_stats.sort_values("media_ocup", ascending=False).iloc[0]
        negativos.append(
            f"<b>Bancada mais lenta ({worst_occ.name}):</b> Média de <b>{worst_occ['media_ocup']:.1f} min</b> por veículo."
        )

    manual_rel = total_ciclos - auto_rel
    rem_queue = (df_f["Action"] == "Remove Assigned Queue").sum()
    negativos.append(
        f"<b>Anomalias e ações manuais:</b> {long_occ} ocupações > 30 min, {short_occ} liberações ≤ 1 min, {manual_rel} liberações manuais e {rem_queue} remoções de fila por analistas."
    )

    return positivos[:3], negativos[:3]


# =========================================================
# 4. UPLOAD E FILTROS LATERAIS
# =========================================================
with st.sidebar:
    st.markdown(f"<h3 style='color:{SHOPEE_ORANGE};margin-top:0;'>📂 Importação da Base</h3>", unsafe_allow_html=True)
    uploaded_files = st.file_uploader(
        "Arraste a pasta .ZIP ou arquivos .CSV / .XLSX",
        type=["zip", "csv", "xlsx", "xls"],
        accept_multiple_files=True,
    )

if not uploaded_files:
    st.info("👆 Envie sua pasta `.zip` ou seus arquivos `.csv`/`.xlsx` na barra lateral esquerda para gerar o dashboard completo.")
    st.stop()

payload = [(f.name, f.getvalue()) for f in uploaded_files]
df = load_uploaded_files(payload)

if df.empty or "Action" not in df.columns or "Dock Name" not in df.columns:
    st.error("Não foi possível identificar as colunas padrão do DockLog (`Update Time`, `Operator`, `Dock Name`, `Action`).")
    st.stop()

occ_df, idle_df, wait_df = compute_operational_metrics(df)

# Filtros na Sidebar
with st.sidebar:
    st.divider()
    st.markdown(f"<h3 style='color:{SHOPEE_ORANGE};'>🎛️ Filtros do Dashboard</h3>", unsafe_allow_html=True)

    all_dates = sorted(df["Date"].unique())
    sel_dates = st.multiselect("Datas", options=all_dates, default=all_dates)

    all_docks = sorted(df["Dock Name"].dropna().unique())
    sel_docks = st.multiselect("Mesas / Bancadas", options=all_docks, default=all_docks)

    all_cats = sorted(df["Op_Category"].unique())
    sel_cats = st.multiselect("Perfil do Operador", options=all_cats, default=all_cats)

    hour_range = st.slider("Faixa Horária", 0, 23, (0, 23))

# Aplicação dos filtros
df_f = df[
    (df["Date"].isin(sel_dates))
    & (df["Op_Category"].isin(sel_cats))
    & (df["Hour"].between(hour_range[0], hour_range[1]))
    & (df["Dock Name"].isna() | df["Dock Name"].isin(sel_docks))
]

occ_f = (
    occ_df[
        (occ_df["Date"].isin(sel_dates))
        & (occ_df["Dock Name"].isin(sel_docks))
        & (occ_df["Hour"].between(hour_range[0], hour_range[1]))
    ]
    if not occ_df.empty
    else occ_df
)

idle_f = (
    idle_df[
        (idle_df["Date"].isin(sel_dates))
        & (idle_df["Dock Name"].isin(sel_docks))
        & (idle_df["Hour"].between(hour_range[0], hour_range[1]))
    ]
    if not idle_df.empty
    else idle_df
)

wait_f = (
    wait_df[
        (wait_df["Date"].isin(sel_dates))
        & (wait_df["Dock Name"].isin(sel_docks))
        & (wait_df["Hour"].between(hour_range[0], hour_range[1]))
    ]
    if not wait_df.empty
    else wait_df
)


# =========================================================
# 5. CARDS KPI PRINCIPAIS
# =========================================================
k1, k2, k3, k4, k5 = st.columns(5)

def render_kpi(col, label, value, sub):
    col.markdown(
        f"""
        <div class="kpi-card">
            <div class="kpi-label">{label}</div>
            <div class="kpi-value">{value}</div>
            <div class="kpi-sub">{sub}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

total_ciclos = len(occ_f)
avg_occ = occ_f["Duration Min"].mean() if total_ciclos else 0
med_occ = occ_f["Duration Min"].median() if total_ciclos else 0
avg_idle = idle_f["Idle Min"].mean() if not idle_f.empty else 0
med_idle = idle_f["Idle Min"].median() if not idle_f.empty else 0
avg_wait = wait_f["Wait Min"].mean() if not wait_f.empty else 0
auto_pct = ((occ_f["Release Cat"] == "Sistema (Automático)").mean() * 100) if total_ciclos else 0
manual_analista = len(df_f[df_f["Op_Category"] == "Analista (@shopee.com)"])

render_kpi(k1, "Ciclos Concluídos", f"{total_ciclos:,}".replace(",", "."), f"{df_f['Dock Name'].nunique()} mesas ativas")
render_kpi(k2, "Tempo Médio Ocupada", f"{avg_occ:.1f} min", f"Mediana: {med_occ:.1f} min")
render_kpi(k3, "Tempo p/ Ocupar Bancada", f"{avg_idle:.1f} min", f"Mediana: {med_idle:.1f} min")
render_kpi(k4, "Espera na Fila (Assign)", f"{avg_wait:.1f} min", f"{len(wait_f)} veículos rastreados")
render_kpi(k5, "Liberação Automática", f"{auto_pct:.1f}%", f"{manual_analista} ações de analistas")

# =========================================================
# 6. BLOCO: 3 PONTOS POSITIVOS E 3 PONTOS NEGATIVOS
# =========================================================
pos_list, neg_list = generate_top3_insights(df_f, occ_f, idle_f, wait_f)

c_pos, c_neg = st.columns(2)
with c_pos:
    st.subheader("✅ 3 Pontos Positivos do Histórico")
    for idx, txt in enumerate(pos_list, 1):
        st.markdown(f"<div class='insight-pos'><b>#{idx}</b> — {txt}</div>", unsafe_allow_html=True)

with c_neg:
    st.subheader("⚠️ 3 Pontos Negativos (Pontos de Atenção)")
    for idx, txt in enumerate(neg_list, 1):
        st.markdown(f"<div class='insight-neg'><b>#{idx}</b> — {txt}</div>", unsafe_allow_html=True)

st.divider()

# =========================================================
# 7. ABAS ANALÍTICAS COM GRÁFICOS E RÓTULOS DE DADOS
# =========================================================
tab1, tab2, tab3, tab4 = st.tabs(
    [
        "📊 Desempenho por Mesa",
        "⏱️ Evolução Horária e Fila",
        "👤 Operadores e Ações Manuais",
        "📋 Base Detalhada & Exportação",
    ]
)

with tab1:
    if not occ_f.empty:
        resumo_mesa = occ_f.groupby("Dock Name").agg(
            Ciclos=("Duration Min", "count"),
            Media_Ocupacao=("Duration Min", "mean"),
            Max_Ocupacao=("Duration Min", "max"),
            Release_Manual=("Release Cat", lambda x: (x != "Sistema (Automático)").sum()),
        )
        if not idle_f.empty:
            resumo_mesa = resumo_mesa.join(
                idle_f.groupby("Dock Name")["Idle Min"].mean().rename("Media_Ociosidade")
            )
        else:
            resumo_mesa["Media_Ociosidade"] = 0.0

        resumo_mesa = resumo_mesa.reset_index().sort_values("Ciclos", ascending=False)

        col_a, col_b = st.columns(2)
        with col_a:
            fig_vol = px.bar(
                resumo_mesa,
                x="Dock Name",
                y="Ciclos",
                text="Ciclos",
                title="Volume de Ciclos Concluídos por Mesa",
                color_discrete_sequence=[SHOPEE_ORANGE],
                labels={"Dock Name": "Mesa / Bancada", "Ciclos": "Qtd. Ciclos"},
            )
            fig_vol.update_traces(textposition="outside", textfont_size=11)
            fig_vol.update_layout(plot_bgcolor="white", xaxis_tickangle=-45, showlegend=False)
            st.plotly_chart(fig_vol, use_container_width=True)

        with col_b:
            fig_tempo = go.Figure()
            fig_tempo.add_trace(
                go.Bar(
                    name="Tempo Médio Ocupada (min)",
                    x=resumo_mesa["Dock Name"],
                    y=resumo_mesa["Media_Ocupacao"].round(1),
                    text=resumo_mesa["Media_Ocupacao"].round(1),
                    textposition="outside",
                    marker_color=SHOPEE_ORANGE,
                )
            )
            fig_tempo.add_trace(
                go.Bar(
                    name="Tempo Médio p/ Ocupar (min)",
                    x=resumo_mesa["Dock Name"],
                    y=resumo_mesa["Media_Ociosidade"].fillna(0).round(1),
                    text=resumo_mesa["Media_Ociosidade"].fillna(0).round(1),
                    textposition="outside",
                    marker_color="#2B7A78",
                )
            )
            fig_tempo.update_layout(
                title="Tempo Médio de Ocupação vs. Ociosidade por Mesa (min)",
                barmode="group",
                plot_bgcolor="white",
                xaxis_tickangle=-45,
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            )
            st.plotly_chart(fig_tempo, use_container_width=True)

        st.dataframe(resumo_mesa.round(2), use_container_width=True, hide_index=True)

with tab2:
    col_h1, col_h2 = st.columns(2)
    with col_h1:
        if not occ_f.empty:
            hourly = occ_f.groupby("Hour").agg(
                Ciclos=("Duration Min", "count"),
                Media_Min=("Duration Min", "mean"),
            ).reset_index()
            fig_h = px.line(
                hourly,
                x="Hour",
                y="Ciclos",
                markers=True,
                text="Ciclos",
                title="Volume de Ocupações por Hora do Dia",
                color_discrete_sequence=[SHOPEE_ORANGE],
                labels={"Hour": "Hora", "Ciclos": "Atendimentos"},
            )
            fig_h.update_traces(textposition="top center")
            fig_h.update_layout(plot_bgcolor="white", xaxis=dict(dtick=1))
            st.plotly_chart(fig_h, use_container_width=True)

    with col_h2:
        if not idle_f.empty:
            idle_type = idle_f.groupby("Prev Event")["Idle Min"].agg(["count", "mean", "median"]).reset_index()
            fig_idle = px.bar(
                idle_type,
                x="Prev Event",
                y="mean",
                text=idle_type["mean"].round(1),
                color="Prev Event",
                title="Tempo Médio até Ocupar: Abertura Manual vs. Troca de Veículo",
                color_discrete_sequence=[SHOPEE_ORANGE, "#FFA366"],
                labels={"Prev Event": "Evento Anterior", "mean": "Tempo Médio (min)"},
            )
            fig_idle.update_traces(texttemplate="%{text} min", textposition="outside")
            fig_idle.update_layout(plot_bgcolor="white", showlegend=True)
            st.plotly_chart(fig_idle, use_container_width=True)

with tab3:
    col_o1, col_o2 = st.columns(2)
    with col_o1:
        act_cat = df_f[df_f["Action"] != "Edit Sequence"].groupby(["Action", "Op_Category"]).size().reset_index(name="Qtd")
        fig_act = px.bar(
            act_cat,
            x="Action",
            y="Qtd",
            color="Op_Category",
            text="Qtd",
            title="Ações Operacionais por Perfil (exceto Edit Sequence)",
            labels={"Action": "Ação", "Qtd": "Registros", "Op_Category": "Perfil"},
            color_discrete_sequence=[SHOPEE_ORANGE, "#2B7A78", "#FFB703", "#457B9D", "#6C757D"],
        )
        fig_act.update_traces(textposition="inside")
        fig_act.update_layout(plot_bgcolor="white")
        st.plotly_chart(fig_act, use_container_width=True)

    with col_o2:
        analistas = df_f[df_f["Op_Category"] == "Analista (@shopee.com)"]
        if not analistas.empty:
            st.markdown("**Auditoria de Intervenções Manuais por Analista**")
            piv_analista = pd.crosstab(analistas["Operator"], analistas["Action"], margins=True, margins_name="Total")
            st.dataframe(piv_analista, use_container_width=True)
        else:
            st.info("Nenhuma ação de analista no filtro selecionado.")

with tab4:
    st.markdown("**Ciclos Completos Calculados (Ocupação e Liberação)**")
    st.dataframe(occ_f, use_container_width=True, hide_index=True)
    if not occ_f.empty:
        csv_export = occ_f.to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            label="⬇️ Baixar Relatório de Ciclos (.CSV)",
            data=csv_export,
            file_name="relatorio_ciclos_docklog.csv",
            mime="text/csv",
        )
