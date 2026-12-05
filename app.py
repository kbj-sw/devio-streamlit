from datetime import date

import requests
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

BOJ_API_BASE = "https://www.stat-search.boj.or.jp/api/v1/getDataCode"


@st.cache_data(ttl=3600)
def fetch_boj_data(codes: tuple[str, ...], start_date: str, end_date: str) -> dict:
    """日本銀行の時系列統計データAPIからデータを取得する"""
    params = {
        "format": "json",
        "lang": "jp",
        "db": "PF02",
        "code": ",".join(codes),
        "startDate": start_date,
        "endDate": end_date,
    }
    try:
        response = requests.get(BOJ_API_BASE, params=params, timeout=30)
        response.raise_for_status()
        return response.json()
    except requests.exceptions.RequestException as e:
        return {"STATUS": 0, "MESSAGE": f"APIリクエストに失敗しました: {e}"}


def parse_time_series(result: dict) -> pd.DataFrame:
    """APIレスポンスの1系列をDataFrameに変換する"""
    dates = result["VALUES"]["SURVEY_DATES"]
    values = result["VALUES"]["VALUES"]
    df = pd.DataFrame({"date": dates, "value": values})
    df["date"] = pd.to_datetime(df["date"].astype(str), format="%Y%m")
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df = df.dropna(subset=["value"])
    return df


def main():
    st.set_page_config(page_title="政府債務データダッシュボード", layout="wide")
    st.title("政府債務データダッシュボード")
    st.caption("データソース: 日本銀行 時系列統計データ検索サイト API")

    # サイドバーで期間設定
    st.sidebar.header("データ取得条件")
    min_date = date(1982, 4, 1)
    max_date = date(2026, 12, 1)
    date_range = st.sidebar.slider(
        "期間",
        min_value=min_date,
        max_value=max_date,
        value=(min_date, max_date),
        format="YYYY年MM月",
    )
    start_date = date_range[0].strftime("%Y%m")
    end_date = date_range[1].strftime("%Y%m")

    # タブで表示を切り替え
    tab1, tab2 = st.tabs(["政府債務の時系列推移", "保有者別内訳"])

    # --- タブ1: 政府債務の時系列推移 ---
    with tab1:
        st.header("政府債務残高の推移")

        debt_codes = ("PFGD1", "PFGD11", "PFGD@01", "PFGD18")
        code_names = {
            "PFGD1": "政府債務合計",
            "PFGD11": "内国債",
            "PFGD@01": "国庫短期証券",
            "PFGD18": "借入金",
        }

        with st.spinner("日本銀行APIからデータを取得中..."):
            data = fetch_boj_data(debt_codes, start_date, end_date)

        if data["STATUS"] != 200:
            st.error(f"APIエラー: {data['MESSAGE']}")
            return

        # 各系列のDataFrameを結合
        dfs = []
        for result in data["RESULTSET"]:
            code = result["SERIES_CODE"]
            name = code_names.get(code, result["NAME_OF_TIME_SERIES_J"])
            df = parse_time_series(result)
            df["series"] = name
            df["value_cho"] = df["value"] / 10000  # 億円 → 兆円
            dfs.append(df)

        combined_df = pd.concat(dfs, ignore_index=True)

        # 最新月の政府債務合計をメトリクスで表示
        total_df = combined_df[combined_df["series"] == "政府債務合計"].sort_values(
            "date"
        )
        if not total_df.empty:
            latest = total_df.iloc[-1]
            prev = total_df.iloc[-2] if len(total_df) > 1 else None
            delta = (
                f"{latest['value_cho'] - prev['value_cho']:.1f}兆円"
                if prev is not None
                else None
            )
            col1, col2, col3 = st.columns(3)
            with col1:
                st.metric(
                    label="政府債務合計（最新月）",
                    value=f"{latest['value_cho']:,.1f}兆円",
                    delta=delta,
                )
            with col2:
                st.metric(
                    label="データ期間",
                    value=f"{total_df['date'].min().strftime('%Y年%m月')} 〜 {latest['date'].strftime('%Y年%m月')}",
                )
            with col3:
                st.metric(label="データ件数", value=f"{len(total_df)}ヶ月分")

        # 折れ線グラフ: 政府債務合計の推移
        fig_total = px.line(
            combined_df[combined_df["series"] == "政府債務合計"],
            x="date",
            y="value_cho",
            title="政府債務合計の推移（兆円）",
            labels={"date": "年月", "value_cho": "金額（兆円）"},
        )
        fig_total.update_layout(hovermode="x unified")
        st.plotly_chart(fig_total, use_container_width=True)

        # 内訳の推移
        fig_breakdown = px.area(
            combined_df[combined_df["series"] != "政府債務合計"],
            x="date",
            y="value_cho",
            color="series",
            title="政府債務の種類別推移（兆円）",
            labels={"date": "年月", "value_cho": "金額（兆円）", "series": "種類"},
        )
        fig_breakdown.update_layout(hovermode="x unified")
        st.plotly_chart(fig_breakdown, use_container_width=True)

        # データテーブル
        with st.expander("データテーブルを表示"):
            pivot_df = combined_df.pivot_table(
                index="date", columns="series", values="value_cho"
            ).reset_index()
            pivot_df["date"] = pivot_df["date"].dt.strftime("%Y-%m")
            st.dataframe(pivot_df, use_container_width=True)

    # --- タブ2: 保有者別内訳 ---
    with tab2:
        st.header("国債の保有者別内訳")

        holder_codes = ("PFGD210", "PFGD220", "PFGD230")
        holder_names = {
            "PFGD210": "政府",
            "PFGD220": "日本銀行",
            "PFGD230": "その他",
        }
        holder_order = ["政府", "日本銀行", "その他"]
        holder_colors = {"政府": "#636EFA", "日本銀行": "#EF553B", "その他": "#00CC96"}

        with st.spinner("日本銀行APIからデータを取得中..."):
            holder_data = fetch_boj_data(holder_codes, start_date, end_date)

        if holder_data["STATUS"] != 200:
            st.error(f"APIエラー: {holder_data['MESSAGE']}")
            return

        holder_dfs = []
        for result in holder_data["RESULTSET"]:
            code = result["SERIES_CODE"]
            name = holder_names.get(code, result["NAME_OF_TIME_SERIES_J"])
            df = parse_time_series(result)
            df["holder"] = name
            df["value_cho"] = df["value"] / 10000
            holder_dfs.append(df)

        holder_combined = pd.concat(holder_dfs, ignore_index=True)

        # 最新月の保有者内訳を円グラフで表示
        latest_date = holder_combined["date"].max()
        latest_holder = holder_combined[holder_combined["date"] == latest_date]

        col1, col2 = st.columns(2)

        with col1:
            fig_pie = px.pie(
                latest_holder,
                values="value_cho",
                names="holder",
                title=f"保有者別内訳 ({latest_date.strftime('%Y年%m月')})",
                hole=0.3,
                color="holder",
                color_discrete_map=holder_colors,
                category_orders={"holder": holder_order},
            )
            fig_pie.update_traces(
                textposition="inside",
                textinfo="label+percent+value",
                texttemplate="%{label}<br>%{value:,.1f}兆円<br>(%{percent})",
            )
            st.plotly_chart(fig_pie, use_container_width=True)

        with col2:
            # メトリクス表示
            for _, row in latest_holder.iterrows():
                st.metric(
                    label=f"{row['holder']}",
                    value=f"{row['value_cho']:,.1f}兆円",
                )

        # 保有者別の推移（積み上げ面グラフ）
        fig_holder_area = px.area(
            holder_combined,
            x="date",
            y="value_cho",
            color="holder",
            title="保有者別残高の推移（兆円）",
            labels={"date": "年月", "value_cho": "金額（兆円）", "holder": "保有者"},
            color_discrete_map=holder_colors,
            category_orders={"holder": holder_order},
        )
        fig_holder_area.update_layout(hovermode="x unified")
        st.plotly_chart(fig_holder_area, use_container_width=True)

        # 保有者別の構成比推移
        holder_pivot = holder_combined.pivot_table(
            index="date", columns="holder", values="value_cho"
        )
        holder_pct = holder_pivot.div(holder_pivot.sum(axis=1), axis=0) * 100

        fig_pct = go.Figure()
        for name in holder_order:
            if name in holder_pct.columns:
                fig_pct.add_trace(
                    go.Scatter(
                        x=holder_pct.index,
                        y=holder_pct[name],
                        name=name,
                        stackgroup="one",
                        hovertemplate="%{y:.1f}%",
                        line=dict(color=holder_colors[name]),
                    )
                )
        fig_pct.update_layout(
            title="保有者別構成比の推移（%）",
            xaxis_title="年月",
            yaxis_title="構成比（%）",
            hovermode="x unified",
        )
        st.plotly_chart(fig_pct, use_container_width=True)

        # データテーブル
        with st.expander("データテーブルを表示"):
            holder_table = holder_combined.pivot_table(
                index="date", columns="holder", values="value_cho"
            ).reset_index()
            holder_table["date"] = holder_table["date"].dt.strftime("%Y-%m")
            st.dataframe(holder_table, use_container_width=True)


if __name__ == "__main__":
    main()
