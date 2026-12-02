from pathlib import Path
import csv
import io
import pandas as pd

SOURCE = 'https://data.seoul.go.kr/dataList/OA-12914/F/1/datasetView.do'
FILE = 'CARD_SUBWAY_MONTH_202610.csv'
DAYS = ['월', '화', '수', '목', '금', '토', '일']
TYPES = ['평일', '주말']
COLORS = {'평일': '#2563a6', '주말': '#d97732'}


def load_data(raw):
    # UTF-8 및 국내 CSV에 흔한 CP949 인코딩을 지원합니다.
    for enc in ('utf-8-sig', 'cp949'):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError('CSV 파일의 문자 인코딩을 읽을 수 없습니다.')
    reader = csv.reader(io.StringIO(text))
    header = next(reader, [])
    # 공백이나 추가 빈 열이 있는 원본 CSV도 처리합니다.
    header = [''.join(s.split()) for s in header]
    aliases = {
        '날짜': ['사용일자', '사용일', '일자', '날짜', 'USE_YMD'],
        '호선': ['호선명', '노선명', '호선', 'SBWY_ROUT_LN_NM', 'LINE_NUM'],
        '역명': ['역명', '지하철역', '지하철역명', '역', 'SBWY_STNS_NM', 'SUB_STA_NM'],
        '승차': ['승차총승객수', '승차승객수', '승차인원', '승차', 'GTON_TNOPE', 'RIDE_PASGR_NUM'],
        '하차': ['하차총승객수', '하차승객수', '하차인원', '하차', 'GTOFF_TNOPE', 'ALIGHT_PASGR_NUM'],
    }
    positions = {}
    for key, names in aliases.items():
        found = next((header.index(n) for n in names if n in header), None)
        if found is None:
            raise ValueError(f'{key} 열을 찾지 못했습니다. CSV 열: {header}')
        positions[key] = found
    rows = [[r[i] if i < len(r) else None for i in positions.values()] for r in reader if any(r)]
    df = pd.DataFrame(rows, columns=list(positions))
    original = len(df)
    df['날짜'] = pd.to_datetime(df['날짜'].astype(str).str.strip().str.replace(r'[-./]', '', regex=True), format='%Y%m%d', errors='coerce')
    for c in ('호선', '역명'):
        df[c] = df[c].astype('string').str.strip().replace('', pd.NA)
    for c in ('승차', '하차'):
        df[c] = pd.to_numeric(df[c].astype(str).str.replace(',', '', regex=False).str.strip(), errors='coerce')
    df = df.dropna(subset=list(positions))
    df = df[(df['승차'] >= 0) & (df['하차'] >= 0)]
    df = df[df['날짜'].between('2026-10-01', '2026-10-31')]
    dropped = original - len(df)
    # 동일한 날짜·호선·역의 중복은 임의 합산하지 않고 오류로 안내합니다.
    df = df.copy()
    if df.duplicated(['날짜', '호선', '역명']).any():
        raise ValueError('날짜·호선·역명이 중복된 행이 있습니다. 원본을 확인해야 합니다.')
    if df.empty:
        raise ValueError('2026년 10월의 유효한 데이터가 없습니다.')
    df['요일'] = df['날짜'].dt.dayofweek.map(dict(enumerate(DAYS)))
    df['구분'] = df['날짜'].dt.dayofweek.map(lambda n: '평일' if n < 5 else '주말')
    df['승하차 합계'] = df['승차'] + df['하차']
    return df, original, dropped


def summarize(df, metric):
    daily = df.groupby(['날짜', '요일', '구분'], as_index=False)[metric].sum().sort_values('날짜')
    by_type = daily.groupby('구분', as_index=False).agg(일평균=(metric, 'mean'), 일수=('날짜', 'nunique'))
    by_day = daily.groupby(['요일', '구분'], as_index=False).agg(일평균=(metric, 'mean'), 일수=('날짜', 'nunique'))
    stations = df.groupby(['호선', '역명'], as_index=False).agg(일평균=(metric, 'mean'), 관측일수=('날짜', 'nunique'))
    stations['호선·역'] = stations['호선'] + ' · ' + stations['역명']
    top = stations.nlargest(10, '일평균').sort_values('일평균')
    return daily, by_type, by_day, top


def main():
    import streamlit as st
    import plotly.express as px
    st.set_page_config(page_title='서울 지하철 이용 패턴', layout='wide')
    st.title('서울시 지하철 이용 패턴 분석')
    st.caption('2026년 10월 | 서울특별시 교통카드 집계 데이터')
    st.markdown('**분석 질문: 평일과 주말의 지하철 이용 패턴은 어떻게 다른가?**')
    path = Path(__file__).with_name(FILE)
    if not path.exists():
        st.warning('GitHub 저장소에 공식 CSV 파일을 함께 올려주세요.')
        st.markdown(f'[공식 데이터 다운로드]({SOURCE})')
        st.stop()
    try:
        df, original, dropped = st.cache_data(load_data)(path.read_bytes())
    except (ValueError, OSError) as e:
        st.error(str(e))
        st.stop()
    st.sidebar.header('분석 조건')
    options = sorted(df['호선'].unique().tolist())
    lines = st.sidebar.multiselect('호선 선택 (비워 두면 전체)', options)
    start = df['날짜'].min().date()
    end = df['날짜'].max().date()
    dates = st.sidebar.date_input('분석 기간', value=(start, end), min_value=start, max_value=end)
    kinds = st.sidebar.multiselect('요일 유형', TYPES, default=TYPES)
    metric = st.sidebar.radio('이용량 기준', ['승차', '하차', '승하차 합계'])
    st.sidebar.caption('평일: 월~금 / 주말: 토~일. 공휴일은 달력 요일 기준으로 분류합니다.')
    if not isinstance(dates, (list, tuple)) or len(dates) != 2:
        st.info('시작일과 종료일을 모두 선택해주세요.')
        st.stop()
    f = df[df['날짜'].between(pd.Timestamp(dates[0]), pd.Timestamp(dates[1])) & df['구분'].isin(kinds)]
    if lines:
        f = f[f['호선'].isin(lines)]
    if f.empty:
        st.warning('선택한 조건에 해당하는 데이터가 없습니다.')
        st.stop()
    daily, by_type, by_day, top = summarize(f, metric)
    c1, c2, c3 = st.columns(3)
    c1.metric(f'총 {metric} 건수', f'{f[metric].sum():,.0f}건')
    c2.metric('일평균 이용량', f'{daily[metric].mean():,.0f}건')
    c3.metric('집계 일수', f'{len(daily)}일')
    st.caption('일평균 = 선택 조건의 일별 합계 평균. 승하차 합계는 두 종류의 기록을 합산한 값입니다.')
    values = by_type.set_index('구분')['일평균']
    if all(k in values.index for k in TYPES) and values['평일'] > 0:
        diff = (values['주말'] / values['평일'] - 1) * 100
        direction = '적습니다' if diff < 0 else '많습니다' if diff > 0 else '같습니다'
        result = f'주말의 일평균 이용량은 평일보다 {abs(diff):.1f}% {direction}.' if diff != 0 else '주말과 평일의 일평균 이용량이 같습니다.'
        st.info(f'핵심 결과: 평일 {values["평일"]:,.0f}건, 주말 {values["주말"]:,.0f}건. {result}')
    else:
        st.info('평일과 주말을 모두 선택하면 두 집단의 일평균 이용량 차이를 확인할 수 있습니다.')
    a, b = st.columns(2)
    with a:
        st.subheader('01 | 평일·주말 비교')
        fig = px.bar(by_type, x='구분', y='일평균', color='구분', color_discrete_map=COLORS, category_orders={'구분': TYPES}, hover_data=['일수'])
        fig.update_layout(showlegend=False, yaxis_title='일평균 (건)', xaxis_title=None)
        fig.update_yaxes(rangemode='tozero')
        st.plotly_chart(fig, use_container_width=True)
        st.caption('요일 유형마다 날짜 수가 다르므로 총합 대신 일평균을 비교합니다.')
    with b:
        st.subheader('02 | 요일별 이용량')
        fig = px.bar(by_day, x='요일', y='일평균', color='구분', color_discrete_map=COLORS, category_orders={'요일': DAYS, '구분': TYPES}, hover_data=['일수'])
        fig.update_layout(showlegend=False, yaxis_title='일평균 (건)', xaxis_title=None)
        fig.update_yaxes(rangemode='tozero')
        st.plotly_chart(fig, use_container_width=True)
        st.caption('요일별 이용량을 같은 단위로 비교합니다.')
    st.subheader('03 | 날짜별 이용 추이')
    # 제외된 날짜는 NaN으로 남겨 선이 연결되지 않게 합니다.
    full = pd.DataFrame({'날짜': pd.date_range(dates[0], dates[1])}).merge(daily, on='날짜', how='left')
    fig = px.line(full, x='날짜', y=metric, markers=True, hover_data=['요일', '구분'])
    fig.update_traces(connectgaps=False, line_color='#2563a6')
    fig.update_layout(yaxis_title='이용량 (건)', xaxis_title=None)
    fig.update_yaxes(rangemode='tozero')
    st.plotly_chart(fig, use_container_width=True)
    st.caption('선택하지 않은 요일이나 누락된 날짜는 선을 연결하지 않습니다.')
    st.subheader('04 | 일평균 이용량 상위 10개 호선·역')
    fig = px.bar(top, x='일평균', y='호선·역', orientation='h', hover_data=['관측일수'], color_discrete_sequence=['#357d89'])
    fig.update_layout(xaxis_title='일평균 (건)', yaxis_title=None, height=420)
    fig.update_xaxes(rangemode='tozero')
    st.plotly_chart(fig, use_container_width=True)
    st.caption('각 호선·역의 기록이 존재하는 날만 평균에 포함합니다. 환승역은 호선별로 구분합니다.')
    st.divider()
    with st.expander('데이터 출처 · 전처리 · 분석 한계', expanded=True):
        st.markdown(f'- 출처: 서울특별시 [서울시 지하철호선별 역별 승하차 인원 정보]({SOURCE})\n- 파일: `{FILE}`\n- 원본 {original:,}행 / 제외 {dropped:,}행 / 유효 {len(df):,}행\n- 날짜·호선·역명·승하차 수치가 유효한 행을 사용하고, 2026년 10월만 분석합니다.\n- 월~금은 평일, 토~일은 주말로 분류합니다. 공휴일의 영향을 별도로 통제하지 않았습니다.\n- 교통카드 승하차 기록은 고유 이용자 수, 통행 목적, 열차 혼잡도를 직접 나타내지 않습니다. 신분당선은 원자료에 포함되지 않습니다. 수도권 일부 서울 외 지역의 역이 포함될 수 있습니다.\n- 한 달의 관측 결과이며 계절별·연간 패턴이나 인과관계로 일반화하기 어렵습니다.')
    with st.expander('선택된 데이터 및 집계표'):
        st.dataframe(by_type, use_container_width=True, hide_index=True)
        st.dataframe(f[['날짜', '호선', '역명', '요일', '구분', '승차', '하차']], use_container_width=True, hide_index=True)
        st.download_button('선택 데이터 CSV 다운로드', f.to_csv(index=False).encode('utf-8-sig'), 'filtered_subway.csv', 'text/csv')


if __name__ == '__main__':
    main()
