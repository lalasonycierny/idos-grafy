import pandas as pd
import numpy as np
import plotly.express as px
import plotly.graph_objects as go
import plotly.io as pio
import re
import html
from datetime import datetime
from zoneinfo import ZoneInfo

# 1. Načítanie dát - OPRAVENÁ PÔVODNÁ FUNKČNÁ URL
try:
    df = pd.read_csv("data/obsadenost_data.csv")
except Exception as e:
    print(f"Lokálny súbor nedostupný, skúšam URL. Chyba: {e}")
    df = pd.read_csv("https://raw.githubusercontent.com/lalasonycierny/idos-grafy/main/data/obsadenost_data.csv")

# Úprava dátových typov
df['cas'] = pd.to_datetime(df['cas'])
df['den'] = pd.to_datetime(df['den'])
df['hodina'] = df['cas'].dt.hour
df['den_v_tyzdni'] = df['den'].dt.day_name()
if 'trasa' not in df.columns:
    df['trasa'] = 'Neznáma trasa'
# Aj prázdne/chýbajúce bunky, nielen chýbajúci stĺpec (inak groupby riadky zahodí)
df['trasa'] = df['trasa'].replace(r'^\s*$', np.nan, regex=True).fillna('Neznáma trasa')
_cas_odchodu = df['vlak_popis'].astype(str).str.extract(r'(\d{2}):(\d{2})')
df['hodina_odchodu'] = pd.to_numeric(_cas_odchodu[0], errors='coerce')

# Pomocná tabuľka pre stabilný prepočet kapacity a indexov
idx_last = df.groupby(['den', 'vlak', 'vozen'])['cas'].idxmax()
df_last = df.loc[idx_last].copy()

kapacity = df.groupby(['vlak', 'vozen'])['volne'].max().reset_index().rename(columns={'volne': 'kapacita'})
df_last = df_last.merge(kapacity, on=['vlak', 'vozen'], how='left')
# kapacita 0 (vozeň nikdy nemal voľné miesto) => obsadenosť neznáma (NaN),
# priemery ju tak preskočia namiesto delenia nulou
df_last['obsadenost_pct'] = np.where(
    df_last['kapacita'] > 0,
    ((df_last['kapacita'] - df_last['volne']) / df_last['kapacita'] * 100).clip(lower=0).round(0),
    np.nan)

# Výpočet dynamiky (obsadené/uvoľnené miesta)
df_sorted = df.sort_values(['vlak', 'vozen', 'cas'])
df_sorted['zmena'] = df_sorted.groupby(['vlak', 'vozen'])['volne'].diff()
df_predaj = df_sorted.dropna(subset=['zmena']).copy()
df_predaj['obsadene'] = df_predaj['zmena'].apply(lambda x: abs(x) if x < 0 else 0)
df_predaj['uvolnene'] = df_predaj['zmena'].apply(lambda x: x if x > 0 else 0)

# ==============================================================================
# GRAFY Z PÔVODNÉHO NÁVRHU
# ==============================================================================

# G1: Vývoj voľných miest
df_vlak = df.groupby(['cas', 'vlak', 'vlak_popis'])['volne'].sum().reset_index()
fig1 = px.line(df_vlak, x='cas', y='volne', color='vlak', hover_data=['vlak_popis'], title='Vývoj celkového počtu voľných miest vo vlakoch v čase')
fig1.update_layout(template="plotly_dark", xaxis_title="Dátum a čas", yaxis_title="Voľné miesta")

# G2: Plnenie vozňov (Heatmap)
df_heatmap = df_last.groupby(['vlak', 'vozen'])['obsadenost_pct'].mean().unstack().fillna(0)
fig2 = px.imshow(df_heatmap, labels=dict(x="Vozeň", y="Vlak", color="Obsadenosť (%)"), color_continuous_scale="Viridis", title="Priemerná obsadenosť vozňov pri poslednom meraní (%)")
fig2.update_layout(template="plotly_dark")

# G3: Predaj miest podľa hodiny dňa
df_hodiny = df_predaj.groupby('hodina')[['obsadene', 'uvolnene']].mean().reset_index()
fig3 = go.Figure()
fig3.add_trace(go.Bar(x=df_hodiny['hodina'], y=df_hodiny['obsadene'], name='Obsadené miesta', marker_color='crimson'))
fig3.add_trace(go.Bar(x=df_hodiny['hodina'], y=df_hodiny['uvolnene'], name='Uvoľnené miesta', marker_color='lightseagreen'))
fig3.update_layout(template="plotly_dark", barmode='group', title='Priemerná dynamika zmien kapacity podľa hodiny dňa', xaxis_title='Hodina dňa', yaxis_title='Priemerný počet miest', xaxis=dict(tickmode='linear', tick0=0, dtick=1))

# ==============================================================================
# DOPLNENIE 4 NOVÝCH NÁVRHOV ŠTATISTÍK
# ==============================================================================

# NÁVRH 1: Detekcia kritických dní
poradie_dni = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
sk_dni = {'Monday': 'Pondelok', 'Tuesday': 'Utorok', 'Wednesday': 'Streda', 'Thursday': 'Štvrtok', 'Friday': 'Piatok', 'Saturday': 'Sobota', 'Sunday': 'Nedeľa'}

df_dni = df_last.groupby('den_v_tyzdni')['obsadenost_pct'].mean().reindex(poradie_dni).reset_index()
df_dni['den_v_tyzdni'] = df_dni['den_v_tyzdni'].map(sk_dni)

fig4 = px.bar(df_dni, x='den_v_tyzdni', y='obsadenost_pct', title='Kritické dni: Priemerná finálna obsadenosť vlaku podľa dňa v týždni', color='obsadenost_pct', color_continuous_scale='Reds', labels={'den_v_tyzdni': 'Deň v týždni', 'obsadenost_pct': 'Obsadenosť (%)'})
fig4.update_layout(template="plotly_dark")

# NÁVRH 2: Časový predstih nákupu
def extrahuj_hodiny_pred_odchodom(popis):
    match = re.search(r'(\d{2}):(\d{2})', str(popis))
    if match:
        return int(match.group(1)), int(match.group(2))
    return None, None

df_predstih = df_predaj.merge(df[['cas', 'vlak', 'vlak_popis']].drop_duplicates(subset=['cas', 'vlak']), on=['cas', 'vlak'], how='left')

predstihy_list = [] # OPRAVENÉ: Pridané chýbajúce zátvorky
for idx, row in df_predstih.iterrows():
    h, m = extrahuj_hodiny_pred_odchodom(row['vlak_popis_x'])
    if h is not None:
        cas_odchodu = row['cas'].replace(hour=h, minute=m, second=0)
        if cas_odchodu < row['cas']:
            cas_odchodu += pd.Timedelta(days=1)
        
        rozdiel_hodin = (cas_odchodu - row['cas']).total_seconds() / 3600.0
        if rozdiel_hodin >= 0:
            predstihy_list.append((rozdiel_hodin, row['obsadene']))

df_res_predstih = pd.DataFrame(predstihy_list, columns=['hodiny_pred', 'obsadene'])

def kategorizuj_cas(h):
    if h <= 1: return 'Menej ako 1h pred odchodom'
    elif h <= 4: return '1h až 4h pred odchodom'
    elif h <= 12: return '4h až 12h pred odchodom'
    elif h <= 24: return '12h až 24h pred odchodom'
    else: return 'Viac ako 24h vopred'

df_res_predstih['Kategória predstihu'] = df_res_predstih['hodiny_pred'].apply(kategorizuj_cas)
df_pie_data = df_res_predstih.groupby('Kategória predstihu')['obsadene'].sum().reset_index()

fig5 = px.pie(df_pie_data, values='obsadene', names='Kategória predstihu', title='Kedy cestujúci nakupujú (Rozdelenie predstihu nákupu lístkov)')
fig5.update_layout(template="plotly_dark")

# NÁVRH 3: Porovnanie časových kategórií dňa
def kategoria_dna(popis):
    h, _ = extrahuj_hodiny_pred_odchodom(popis)
    if h is None: return 'Neznáme'
    if 4 <= h < 10: return 'Ranná špička (04:00 - 10:00)'
    elif 10 <= h < 16: return 'Cezdeň (10:00 - 16:00)'
    elif 16 <= h < 21: return 'Poobedná špička (16:00 - 21:00)'
    else: return 'Nočné spoje (21:00 - 04:00)'

df_last['kategoria_dna'] = df_last['vlak_popis'].apply(kategoria_dna)
df_kat_dna = df_last.groupby('kategoria_dna')['obsadenost_pct'].mean().reset_index()

fig6 = px.bar(df_kat_dna, x='kategoria_dna', y='obsadenost_pct', title='Vyťaženosť spojov podľa kategórie dennej hodiny odchodu', text_auto=True, color='kategoria_dna')
fig6.update_layout(template="plotly_dark", showlegend=False)

# NÁVRH 4: Index stability / fluktuácie
df_fluktuacia = df_predaj.groupby('vlak').agg(
    celkove_obsadene=('obsadene', 'sum'),
    celkove_stornovane=('uvolnene', 'sum')
).reset_index()

df_fluktuacia['Index fluktuácie (%)'] = ((df_fluktuacia['celkove_stornovane'] / (df_fluktuacia['celkove_obsadene'] + 1)) * 100).round(1)
df_fluktuacia = df_fluktuacia.sort_values(by='Index fluktuácie (%)', ascending=False)

fig7 = px.bar(df_fluktuacia, x='vlak', y='Index fluktuácie (%)', title='Index stability: Ktoré vlaky trpia najväčším počtom stornovaných lístkov?', text_auto=True)
fig7.update_layout(template="plotly_dark")


# ==============================================================================
# KPI A ĎALŠIE ŠTATISTIKY
# ==============================================================================
PLOTLY_CONFIG = {'responsive': True, 'displaylogo': False}
def uprav_fig(fig, height=460):
    fig.update_layout(template="plotly_dark", autosize=True, height=height,
                      margin=dict(l=55, r=25, t=65, b=55),
                      legend=dict(orientation='h', yanchor='bottom', y=1.02, x=0))
    return fig

for _f in (fig1, fig2, fig3, fig4, fig5, fig6, fig7):
    uprav_fig(_f)
fig1.update_layout(height=560)
fig2.update_layout(height=620)

# Finálna obsadenosť celého vlaku (vážená kapacitou vozňov).
# Zoskupenie len podľa ['den', 'vlak']: trasa/popis/hodina sa v rámci dňa menia
# (napr. "odchod ≈ 14:15-15:26") a vlak by sa inak rozdelil na viac riadkov.
# KPI a nové grafy (8-11) počítame len z už odídených vlakov, inak by
# "finálna" obsadenosť zahŕňala aj dnešné/zajtrajšie spoje pred odchodom.
# Každá nová sekcia má vlastný try/except, aby jedna chyba nezabila celý výstup.
def _sekcia(nadpis, fig):
    return (f'<h2>{nadpis}</h2><div class="container">'
            f"{pio.to_html(fig, full_html=False, include_plotlyjs=False, config=PLOTLY_CONFIG)}</div>")

df_vlak_den = pd.DataFrame(columns=['den', 'trasa', 'vlak', 'vlak_popis',
                                    'hodina_odchodu', 'volne', 'kapacita', 'obsadenost_pct'])
_naj = pd.DataFrame(columns=['vlak', 'trasa', 'mean', 'count'])
kpi_html = ""
try:
    _vsetky = df_last.groupby(['den', 'vlak'], dropna=False).agg(
        volne=('volne', 'sum'), kapacita=('kapacita', 'sum'),
        trasa=('trasa', 'first'), vlak_popis=('vlak_popis', 'first'),
        hodina_odchodu=('hodina_odchodu', 'max')).reset_index()
    _vsetky['trasa'] = _vsetky['trasa'].replace(r'^\s*$', np.nan, regex=True).fillna('Neznáma trasa')
    _vsetky['obsadenost_pct'] = np.where(
        _vsetky['kapacita'] > 0,
        ((_vsetky['kapacita'] - _vsetky['volne']) / _vsetky['kapacita'] * 100).clip(0, 100),
        np.nan)
    _now = datetime.now(ZoneInfo("Europe/Bratislava"))
    _dnes = pd.Timestamp(_now.date())
    _den_norm = _vsetky['den'].dt.normalize()
    # Odídený: deň < dnes, alebo dnes a hodina odchodu < aktuálna hodina.
    # Chýbajúca hodina => dnešný vlak do KPI nepatrí (porovnanie s NaN je False).
    _odidene = (_den_norm < _dnes) | ((_den_norm == _dnes) & (_vsetky['hodina_odchodu'] < _now.hour))
    df_vlak_den = _vsetky[_odidene & (_vsetky['kapacita'] > 0)].dropna(subset=['obsadenost_pct']).copy()
    print(f"KPI/grafy 8-11: {len(df_vlak_den)} odídených vlakodní "
          f"(z {len(_vsetky)} celkom, teraz {_now:%d.%m.%Y %H:%M} Europe/Bratislava)")

    kpi_priemer = df_vlak_den['obsadenost_pct'].mean()
    kpi_plne = (df_vlak_den['obsadenost_pct'] >= 90).mean() * 100 if len(df_vlak_den) else np.nan
    kpi_vlakov = df_vlak_den['vlak'].nunique()
    kpi_dni = df_vlak_den['den'].nunique()
    kpi_od = df['cas'].min().strftime('%d.%m.%Y')
    kpi_do = df['cas'].max().strftime('%d.%m.%Y %H:%M')
    _naj = df_vlak_den.groupby('vlak').agg(
        mean=('obsadenost_pct', 'mean'), count=('obsadenost_pct', 'count'),
        trasa=('trasa', 'first')).reset_index()
    _naj = _naj[_naj['count'] >= 5].sort_values('mean', ascending=False)
    kpi_najplnsi = f"{_naj.iloc[0]['vlak']} ({_naj.iloc[0]['mean']:.0f} %)" if len(_naj) else '—'
    kpi_najtrasa = _naj.iloc[0]['trasa'] if len(_naj) else ''
    kpi_html = f"""
    <div class="kpis">
        <div class="kpi"><b>{kpi_priemer:.1f} %</b><span>priemerná finálna obsadenosť (odídené vlaky)</span></div>
        <div class="kpi"><b>{html.escape(str(kpi_najplnsi))}</b><span>najplnší vlak · {html.escape(str(kpi_najtrasa))}</span></div>
        <div class="kpi"><b>{kpi_plne:.1f} %</b><span>vlakodní obsadených na 90 % a viac</span></div>
        <div class="kpi"><b>{kpi_vlakov}</b><span>sledovaných vlakov za {kpi_dni} dní</span></div>
        <div class="kpi"><b>{kpi_do}</b><span>posledné dáta (od {kpi_od})</span></div>
    </div>"""
except Exception as e:
    print(f"CHYBA KPI sekcie, pokračujem bez nej: {e!r}")

# Najplnšie vlaky
sekcia8_html = ""
try:
    df_top = _naj.head(10).sort_values('mean').copy()
    df_top['popis'] = df_top['vlak'].astype(str) + ' · ' + df_top['trasa'].astype(str)
    fig8 = px.bar(df_top, x='mean', y='popis', orientation='h', text_auto='.0f',
                  color='mean', color_continuous_scale=['#2e7d32', '#ffb300', '#c62828'],
                  range_color=[0, 100],
                  labels={'mean': 'Priemerná finálna obsadenosť (%)', 'popis': ''},
                  title='10 najplnších vlakov (priemer, min. 5 dní merania)')
    uprav_fig(fig8, 480); fig8.update_layout(coloraxis_showscale=False, xaxis_range=[0, 100])
    sekcia8_html = _sekcia("8. Najplnšie vlaky", fig8)
except Exception as e:
    print(f"CHYBA sekcie 8 (najplnšie vlaky), pokračujem bez nej: {e!r}")

# Obsadenosť trás
sekcia9_html = ""
try:
    df_trasy = df_vlak_den.groupby('trasa')['obsadenost_pct'].agg(['mean', 'count']).reset_index().sort_values('mean', ascending=False)
    fig9 = px.bar(df_trasy, x='trasa', y='mean', text_auto='.1f', color='mean',
                  color_continuous_scale=['#2e7d32', '#ffb300', '#c62828'], range_color=[0, 100],
                  labels={'mean': 'Priemerná finálna obsadenosť (%)', 'trasa': 'Trasa'},
                  title='Obsadenosť podľa trasy', hover_data=['count'])
    uprav_fig(fig9); fig9.update_layout(coloraxis_showscale=False, yaxis_range=[0, 100])
    sekcia9_html = _sekcia("9. Obsadenosť podľa trasy", fig9)
except Exception as e:
    print(f"CHYBA sekcie 9 (obsadenosť trás), pokračujem bez nej: {e!r}")

# Heatmapa deň v týždni × hodina odchodu
sekcia10_html = ""
try:
    df_heat = df_vlak_den.dropna(subset=['hodina_odchodu']).copy()
    df_heat['den_sk'] = df_heat['den'].dt.day_name().map(sk_dni)
    df_heat['hodina_odchodu'] = df_heat['hodina_odchodu'].astype(int)
    _dni_sk = [sk_dni[d] for d in poradie_dni]
    if len(df_heat):
        _pivot = df_heat.pivot_table(index='den_sk', columns='hodina_odchodu',
                                     values='obsadenost_pct', aggfunc='mean')
    else:
        # Regex na hodinu odchodu nič nenašiel / žiadne odídené vlaky:
        # prázdna heatmapa namiesto pádu celej stránky
        _pivot = pd.DataFrame(np.nan, index=_dni_sk, columns=range(24))
    _pivot = _pivot.reindex(index=_dni_sk, columns=range(24))
    fig10 = px.imshow(_pivot, labels=dict(x='Hodina odchodu', y='', color='Obsadenosť (%)'),
                      color_continuous_scale=['#1b5e20', '#ffb300', '#b71c1c'], zmin=0, zmax=100,
                      text_auto='.0f', title='Kedy je najplnšie: deň v týždni × hodina odchodu (%)')
    uprav_fig(fig10, 440)
    sekcia10_html = _sekcia("10. Kedy je najplnšie", fig10)
except Exception as e:
    print(f"CHYBA sekcie 10 (heatmapa), pokračujem bez nej: {e!r}")

# Rozdelenie finálnej obsadenosti
sekcia11_html = ""
try:
    fig11 = px.histogram(df_vlak_den, x='obsadenost_pct', nbins=20, color_discrete_sequence=['#42a5f5'],
                         labels={'obsadenost_pct': 'Finálna obsadenosť vlaku (%)'},
                         title='Rozdelenie finálnej obsadenosti vlakov')
    fig11.add_vline(x=90, line_dash='dash', line_color='#ef5350', annotation_text='90 %')
    uprav_fig(fig11)
    fig11.update_layout(yaxis_title='Počet vlakodní', bargap=0.05)
    sekcia11_html = _sekcia("11. Rozdelenie obsadenosti", fig11)
except Exception as e:
    print(f"CHYBA sekcie 11 (histogram), pokračujem bez nej: {e!r}")

# --- Tabuľka storn ---
df_storna = df_predaj[df_predaj['zmena'] > 0].sort_values('cas', ascending=False).head(15)
storna_rows = ""
for _, r in df_storna.iterrows():
    storna_rows += f"<tr><td>{r['cas'].strftime('%d.%m. %H:%M')}</td><td>{html.escape(str(r['vlak']))}</td><td>{html.escape(str(r['vozen']))}</td><td>+{int(r['zmena'])} miesta</td></tr>"

# --- Generovanie výsledného HTML ---
html_content = f"""
<!DOCTYPE html>
<html lang="sk">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>IDOS - Pokročilé štatistiky obsadenosti</title>
    <style>
        :root {{ color-scheme: dark; }}
        * {{ box-sizing: border-box; }}
        body {{ background:#0e141b; color:#e8eef4; font-family:system-ui,sans-serif; margin:0; padding:24px 14px 48px; display:flex; flex-direction:column; align-items:center; }}
        h1 {{ font-size:1.6rem; margin:.2em 0; text-align:center; }}
        .sub {{ color:#9db0c0; margin-bottom:10px; text-align:center; }}
        h2 {{ color:#ffb300; margin-top:42px; width:100%; max-width:1200px; border-bottom:2px solid #1565c0; padding-bottom:8px; font-size:1.2rem; }}
        .container {{ width:100%; max-width:1200px; margin-top:10px; background:#16202b; border:1px solid #2a3948; border-radius:12px; padding:8px; overflow-x:auto; }}
        table {{ width:100%; max-width:1200px; border-collapse:collapse; margin-top:15px; background:#16202b; border-radius:12px; overflow:hidden; }}
        th, td {{ padding:10px 14px; text-align:left; border-bottom:1px solid #2a3948; }}
        th {{ background:#1d2a38; color:#ffb300; }}
        tr:hover td {{ background:#1a2836; }}
        .kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:12px; width:100%; max-width:1200px; margin-top:14px; }}
        .kpi {{ background:#16202b; border:1px solid #2a3948; border-top:3px solid #ffb300; border-radius:12px; padding:14px 16px; }}
        .kpi b {{ display:block; font-size:1.45rem; line-height:1.15; }}
        .kpi span {{ color:#9db0c0; font-size:.88rem; }}
        @media (max-width:640px) {{ body {{ padding:14px 8px 32px; }} th,td {{ padding:8px; font-size:.9rem; }} }}
    </style>
</head>
<body>
    <h1>Súhrnné štatistiky obsadenosti vlakov</h1>
    <p class="sub">Aktualizované automaticky každých 6 hodín · <a href="index.html" style="color:#64b5f6">história a grafy</a></p>
    {kpi_html}
    <h2>1. Vývoj voľných miest</h2>
    <div class="container">{pio.to_html(fig1, full_html=False, include_plotlyjs='cdn', config=PLOTLY_CONFIG)}</div>
    <h2>2. Plnenie jednotlivých vozňov</h2>
    <div class="container">{pio.to_html(fig2, full_html=False, include_plotlyjs=False, config=PLOTLY_CONFIG)}</div>
    <h2>3. Dynamika nákupov a storna počas dňa</h2>
    <div class="container">{pio.to_html(fig3, full_html=False, include_plotlyjs=False, config=PLOTLY_CONFIG)}</div>
    <h2>4. Vyťaženosť v dňoch týždňa (Návrh 1)</h2>
    <div class="container">{pio.to_html(fig4, full_html=False, include_plotlyjs=False, config=PLOTLY_CONFIG)}</div>
    <h2>5. Kedy ľudia kupujú lístky pred odchodom (Návrh 2)</h2>
    <div class="container">{pio.to_html(fig5, full_html=False, include_plotlyjs=False, config=PLOTLY_CONFIG)}</div>
    <h2>6. Vyťaženosť spojov podľa kategórie dňa (Návrh 3)</h2>
    <div class="container">{pio.to_html(fig6, full_html=False, include_plotlyjs=False, config=PLOTLY_CONFIG)}</div>
    <h2>7. Index fluktuácie a storna lístkov (Návrh 4)</h2>
    <div class="container">{pio.to_html(fig7, full_html=False, include_plotlyjs=False, config=PLOTLY_CONFIG)}</div>
    {sekcia8_html}
    {sekcia9_html}
    {sekcia10_html}
    {sekcia11_html}
    <h2>12. Posledné zaznamenané uvoľnenia miest (Storná)</h2>
    <table>
        <thead><tr><th>Čas detekcie</th><th>Vlak</th><th>Vozeň</th><th>Počet vrátených miest</th></tr></thead>
        <tbody>{storna_rows if storna_rows else '<tr><td colspan="4">Žiadne nedávne storná.</td></tr>'}</tbody>
    </table>
</body>
</html>
"""

with open("indexx.html", "w", encoding="utf-8") as f:
    f.write(html_content)
print("Súbor indexx.html bol úspešne vygenerovaný!")
