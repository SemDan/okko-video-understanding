"""Build a local, offline HTML report from a saved experiment; no API calls."""

import argparse
import base64
import hashlib
import json
import math
from pathlib import Path
import subprocess


def inspect_analysis(analysis, duration):
    issues = []
    if not isinstance(analysis, dict):
        return {"issues": ["Ответ модели не является JSON-объектом."], "scene_count": 0,
                "event_count": 0, "character_count": 0, "semantic_accuracy": None}
    characters = analysis.get("characters", [])
    scenes = analysis.get("scenes", [])
    if not isinstance(characters, list) or not isinstance(scenes, list):
        return {"issues": ["Поля characters и scenes должны быть массивами."], "scene_count": 0,
                "event_count": 0, "character_count": 0, "semantic_accuracy": None}
    ids = [c.get("id") for c in characters if isinstance(c, dict)]
    if len(set(str(i) for i in ids)) != len(ids):
        issues.append("Обнаружены повторяющиеся идентификаторы персонажей.")
    event_count = 0
    intervals = []

    def check_item(item, label):
        if not isinstance(item, dict):
            issues.append(f"{label}: элемент не является объектом.")
            return None
        refs = item.get("character_ids", [])
        if not isinstance(refs, list):
            issues.append(f"{label}: character_ids не является массивом.")
        elif any(ref not in ids for ref in refs):
            issues.append(f"{label}: ссылка на неизвестного персонажа.")
        a, b = item.get("start_sec"), item.get("end_sec")
        valid = lambda n: isinstance(n, (int, float)) and not isinstance(n, bool) and math.isfinite(n)
        if not valid(a) or not valid(b):
            issues.append(f"{label}: границы времени отсутствуют или не являются числами.")
            return None
        if a < 0 or b <= a or b > duration + 0.5:
            issues.append(f"{label}: подозрительный интервал {a}–{b} с при длительности {duration:.2f} с.")
        return a, b

    for index, scene in enumerate(scenes, 1):
        interval = check_item(scene, f"Сцена {index}")
        if interval:
            intervals.append(interval)
        if not isinstance(scene, dict):
            continue
        events = scene.get("events", [])
        if not isinstance(events, list):
            issues.append(f"Сцена {index}: events не является массивом.")
            continue
        event_count += len(events)
        for number, event in enumerate(events, 1):
            event_interval = check_item(event, f"Сцена {index}, событие {number}")
            if interval and event_interval and (
                event_interval[0] < interval[0] or event_interval[1] > interval[1]
            ):
                issues.append(f"Сцена {index}, событие {number}: событие выходит за границы сцены.")
    cursor = 0
    for a, b in sorted(intervals):
        if a > cursor + 0.5:
            issues.append(f"Не покрыт сценами интервал {cursor:.1f}–{a:.1f} с.")
        if a < cursor - 0.5:
            issues.append(f"Сцены перекрываются около {a:.1f} с.")
        cursor = max(cursor, b)
    if cursor < duration - 0.5:
        issues.append(f"Не покрыт сценами конец фрагмента {cursor:.1f}–{duration:.1f} с.")
    return {"issues": issues, "scene_count": len(scenes), "event_count": event_count,
            "character_count": len(characters), "semantic_accuracy": None}


HTML = r'''<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Okko · Эксперименты с видео</title>
<style>
:root{--ink:#172039;--muted:#667085;--paper:#f5f4f0;--accent:#7150e6;--line:#e4e3e9;--green:#10795d}*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
header{background:#171c32;color:#fff;padding:44px max(24px,calc((100vw - 1200px)/2));background-image:radial-gradient(ellipse at 90% 0%,#58408c 0%,transparent 60%)}
.brand{font-size:13px;font-weight:700;letter-spacing:.18em;color:#cec1ff}h1{font-size:clamp(30px,5vw,48px);line-height:1.15;letter-spacing:-.04em;margin:20px 0 15px}header p{max-width:760px;color:#cfd1df}
main{max-width:1248px;margin:auto;padding:28px 24px 60px}h2{font-size:23px;letter-spacing:-.025em;margin:0 0 18px}h3{font-size:17px;margin:0 0 10px}p{margin:8px 0 15px}a{color:var(--accent)}
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-bottom:26px}.stat,.card{background:#fff;border:1px solid var(--line);border-radius:18px;padding:22px}.stat b{display:block;font-size:28px;letter-spacing:-.04em}.stat span,.muted{color:var(--muted);font-size:14px}.grid{display:grid;grid-template-columns:1.05fr 1fr;gap:22px}.card{margin-bottom:22px}.video-card{align-self:start;position:sticky;top:20px}video{display:block;width:100%;max-height:430px;background:#101322;border-radius:12px;margin:0 0 16px}.label{font-size:11px;font-weight:750;text-transform:uppercase;letter-spacing:.12em;color:var(--muted)}
.pill{display:inline-block;font-size:12px;font-weight:600;background:#efebfd;color:#5e3fc4;padding:5px 10px;border-radius:20px;margin:0 6px 6px 0}.good{color:var(--green);background:#e5f6ef}.warn{background:#fff4d9;color:#8a5d00}.error{background:#fff0ef;color:#a52c32}.divider{border-top:1px solid var(--line);margin:18px 0}dl{font-size:14px;margin:0}dt{color:var(--muted);margin-top:12px}dd{margin:2px 0;overflow-wrap:anywhere}.scene{border-left:3px solid #d5c9fc;padding-left:17px;margin:22px 0}.scene h3{display:flex;align-items:center;gap:10px;flex-wrap:wrap}.event{padding:14px;background:#f8f8fb;border-radius:10px;margin:10px 0}.event p{margin:6px 0}.evidence{font-size:13px;color:var(--muted);margin-top:10px}.quote{border-left:2px solid #bca9f5;padding:7px 12px;color:#46506a;margin:10px 0}.person{padding:14px 0;border-top:1px solid var(--line)}.person:first-child{border-top:0}
button{font:inherit;cursor:pointer;border:1px solid #ded5fa;border-radius:8px;background:#f5f1ff;color:#5e3fc4;padding:5px 10px;font-size:13px}button:hover,button:focus-visible{background:#e8dfff}button.active{background:var(--accent);color:white}.filters{display:flex;gap:7px;flex-wrap:wrap;margin-bottom:14px}.time{font-variant-numeric:tabular-nums;white-space:nowrap}details{margin-top:14px}summary{cursor:pointer;font-weight:600}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f6f7fa;border-radius:12px;padding:16px;font-size:12px;max-height:500px;overflow:auto}ul{padding-left:22px}.check{padding:15px 18px;border-radius:12px;background:#f5f1ff;margin:12px 0}.check p:last-child{margin-bottom:0}.timeline{display:flex;gap:3px;height:34px;margin:15px 0}.timeline button{padding:0;min-width:8px;border-radius:5px;font-size:11px;overflow:hidden}.footer{color:var(--muted);font-size:12px;padding-top:12px}.status{margin-top:20px}code{font-size:12px}noscript{display:block;padding:24px}
@media(max-width:850px){.grid{grid-template-columns:1fr}.video-card{position:static}.stats{grid-template-columns:repeat(2,1fr)}}@media print{body{background:#fff}header{background:#171c32!important}.grid{display:block}.video-card{position:static}video,.filters,button{display:none}.card{break-inside:avoid}details pre{max-height:none}}
.video-card{position:static}.report-nav{display:flex;flex-wrap:wrap;gap:12px;margin:0 0 22px}.report-nav a{background:#fff;border:1px solid var(--line);border-radius:24px;padding:8px 16px;text-decoration:none;font-size:14px;font-weight:600}#characters-section{border:2px solid #d5c9fc;scroll-margin-top:20px}#characters{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}#characters .person{border:1px solid var(--line);padding:18px;border-radius:12px;background:#faf9ff}#characters h3{color:#5e3fc4}#video-section,#scenes-section{scroll-margin-top:20px}@media(max-width:850px){#characters{grid-template-columns:1fr}}
.experiment-tabs{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px;margin:18px 0 24px}.experiment-tab{text-align:left;padding:18px;border:2px solid var(--line);border-radius:14px;background:#fff;color:var(--ink)}.experiment-tab strong,.experiment-tab span{display:block}.experiment-tab strong{font-size:17px;margin-bottom:8px}.experiment-tab span{font-size:13px;color:var(--muted)}.experiment-tab[aria-selected="true"]{border-color:var(--accent);background:#f1edff}.experiment-tab[aria-selected="true"] strong{color:#5e3fc4}.experiment-tab:focus-visible{outline:3px solid #aa91ff;outline-offset:3px}.collection-summary{color:var(--muted);font-size:14px}.selected-heading{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:18px}.selected-heading h2{margin:0}.source-note{overflow-wrap:anywhere}.stats{grid-template-columns:repeat(4,minmax(0,1fr))}.stat{min-width:0}.stat b{font-size:clamp(20px,2.1vw,28px);overflow-wrap:anywhere}@media(max-width:850px){.stats{grid-template-columns:repeat(2,minmax(0,1fr))}}
.calculator-layout{display:grid;grid-template-columns:320px minmax(0,1fr);gap:22px}.calculator-inputs label{display:block;font-weight:650;margin-bottom:8px}.calculator-inputs input{width:100%;border:1px solid #cbc5dc;border-radius:10px;padding:12px 14px;font:inherit;color:var(--ink);background:#fff;margin-bottom:8px}.calculator-inputs input:focus{outline:2px solid #ad97ef;outline-offset:2px}.calculator-inputs p{font-size:13px;color:var(--muted);margin-bottom:24px}.calculator-results .stats{grid-template-columns:repeat(2,minmax(0,1fr))}.calculator-results .stat b{font-size:25px}#calculator-panel[hidden],#selected-report[hidden]{display:none}#calc-error{padding:14px;border-radius:10px;background:#fff0ef;color:#a52c32;margin-bottom:18px}#calc-error[hidden]{display:none}.calibration-table{width:100%;border-collapse:collapse;font-size:14px}.calibration-table th,.calibration-table td{text-align:left;padding:10px;border-bottom:1px solid var(--line);font-variant-numeric:tabular-nums}.table-scroll{overflow:auto}@media(max-width:850px){.calculator-layout{grid-template-columns:1fr}.calculator-results .stat b{font-size:22px}}
.experiment-picker{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:14px;align-items:end}.experiment-picker label,.basis-control label{display:block;font-size:14px;font-weight:650;margin-bottom:8px}.experiment-picker select,.basis-control select{width:100%;max-width:100%;padding:12px;border:1px solid #cbc5dc;border-radius:10px;font:inherit;background:#fff;color:var(--ink)}.picker-buttons{display:flex;gap:8px}.picker-buttons button{padding:12px}.picker-buttons button:disabled{opacity:.4;cursor:default}.basis-control{max-width:500px;margin-bottom:18px}@media(max-width:850px){.experiment-picker{grid-template-columns:1fr}.experiment-picker select{font-size:13px}}
</style></head><body>
<header><div class="brand">OKKO / RESEARCH LAB</div><h1>Понять видео.<br>Эксперименты VLM.</h1><p>Выберите ролик: видео, персонажи, сцены и исходный ответ модели переключатся вместе. Результаты модели и автоматические проверки показаны отдельно.</p><div id="badges"></div></header>
<main><noscript>Для просмотра отчёта включите JavaScript. Исходные данные доступны в result.json.</noscript>
<div class="label">Коллекция экспериментов</div><div id="collection-summary" class="collection-summary"></div>
<div class="experiment-tabs" id="experiment-tabs" role="tablist" aria-label="Разделы отчёта"></div>
<div id="selected-report" role="tabpanel" aria-labelledby="results-tab"><section class="card experiment-picker"><div><label for="experiment-choice">Выберите видеоролик</label><select id="experiment-choice"></select></div><div class="picker-buttons"><button id="previous-experiment" type="button">← Предыдущий</button><button id="next-experiment" type="button">Следующий →</button></div></section><div class="selected-heading"><h2 id="selected-title"></h2><span id="selected-interval" class="pill"></span></div>
<div class="stats" id="stats"></div>
<nav class="report-nav" aria-label="Разделы отчёта"><a href="#experiment-tabs">Выбрать другой ролик</a><a href="#characters-section">Персонажи</a><a href="#video-section">Видео и описание</a><a href="#scenes-section">Сцены и события</a></nav>
<section class="card" id="characters-section"><div class="label">Ответ VLM · поле characters</div><h2>Персонажи</h2><p class="muted">Описания даны моделью. Идентификаторы действуют только внутри выбранного ролика: c1 из другого прогона может быть другим персонажем. Ручной проверки нет.</p><div id="characters"></div></section>
<div class="grid"><div id="video-section">
<section class="card video-card"><div class="label">Исходный фрагмент</div><h2 id="video-title"></h2><video id="video" controls playsinline preload="metadata"></video><p id="video-error" class="muted" hidden>Браузер не смог воспроизвести видео. Скачайте MP4 или откройте HTML в обычном браузере.</p><p><a id="video-download" download>Скачать видео MP4</a></p><p id="video-caption" class="muted"></p><div id="timeline" class="timeline"></div><div class="label">Краткое описание · ответ VLM</div><div id="summary"></div><details><summary>Технические метаданные</summary><dl id="meta"></dl></details></section>
<section class="card"><div class="label">Результат эксперимента</div><h2>Выводы и ограничения</h2><div id="conclusions"></div><h3>Автоматическая проверка структуры</h3><div id="checks"></div><h3>Ограничения, указанные моделью</h3><div id="limitations"></div></section>
</div><div>
<section class="card" id="scenes-section"><div class="label">Структура фрагмента · по версии модели</div><h2>Сцены и события</h2><div class="filters"><button data-filter="all" class="active">Все события</button><button data-filter="observed">Наблюдаемые</button><button data-filter="inferred">Интерпретации</button></div><div id="scenes"></div></section>
<section class="card"><h2>Данные выбранного эксперимента</h2><p id="downloads"></p><details><summary>JSON, полученный от модели</summary><pre id="parsed"></pre></details><details><summary>Дословный текст модели</summary><pre id="model-text"></pre></details><details><summary>Usage и метаданные</summary><pre id="usage"></pre></details><details><summary>Полный исходный ответ API</summary><pre id="raw"></pre></details><details id="previous-attempts-box" hidden><summary>Предыдущие попытки этого запроса</summary><pre id="previous-attempts"></pre></details></section>
</div></div><p id="source-note" class="footer source-note"></p></div>
<section id="calculator-panel" role="tabpanel" aria-labelledby="calculator-tab" hidden>
<div class="selected-heading"><h2>Калькулятор стоимости и времени</h2><span class="pill warn">Приблизительная оценка</span></div>
<div class="calculator-layout"><section class="card calculator-inputs"><div class="label">Ваш объём</div><h3>Сколько фильмов обработать?</h3><label for="film-count">Количество фильмов</label><input id="film-count" type="number" min="0" step="1" value="10" required inputmode="numeric"><p>Целое число. При нуле стоимость и время партии равны нулю.</p><label for="film-minutes">Средняя длительность, минут</label><input id="film-minutes" type="number" min="1" step="any" value="120" required inputmode="decimal"><p>120 минут — допущение для планирования, а не измеренное среднее по вашему каталогу. Можно изменить.</p><div class="check"><strong>Без новых API-запросов</strong><p>Калькулятор использует сохранённые результаты. Изменение полей ничего не запускает и не расходует средства.</p></div></section>
<div class="calculator-results"><div id="calc-error" role="alert" hidden></div><div id="calc-output" aria-live="polite"><div class="stats" id="calc-stats"></div><section class="card"><h3>Как понимать оценку</h3><div id="calc-explanation"></div><div id="calc-range" class="check"></div><p class="muted">Время партии — сумма последовательных запросов, без параллелизма. Это не задержка одного запроса на всю коллекцию. Не включены подготовка файлов, ручная проверка, повторные запросы и сборка отчёта.</p><p class="muted">Линейная экстраполяция коротких фрагментов не учитывает постоянную часть промпта, рост ответа, ограничения контекста и размера файла, изменения нагрузки и тарифов. Обработка полного фильма одним запросом не проверялась.</p></section></div></div></div>
<section class="card"><div class="label">Измерения, на которых основан расчёт</div><h3>База оценки</h3><div class="basis-control"><label for="calibration-scope">Какие ролики использовать для оценки?</label><select id="calibration-scope"><option value="film">Только фрагменты фильмов</option><option value="stock">Только стоковые ролики Pexels</option><option value="all">Все ролики</option></select></div><div id="calc-basis"></div><div class="table-scroll"><table class="calibration-table"><thead><tr><th>Прогон</th><th>Видео</th><th>Стоимость API</th><th>Время запроса</th></tr></thead><tbody id="calc-measurements"></tbody></table></div><p class="muted">Стоимость на минуту = сумма стоимости / суммарные минуты видео. Время на минуту = сумма времени запросов / суммарные минуты видео. Вес каждого прогона пропорционален длительности видео.</p></section>
</section><p class="footer">Локальный автономный отчёт · Все видео и данные встроены · Без аналитики и внешних библиотек · Ground truth отсутствует: точность содержания не измерена.</p></main>
<script id="experiment-data" type="application/json">__DATA__</script>
<script>
'use strict';
const experiments=JSON.parse(document.getElementById('experiment-data').textContent).experiments;
const $=id=>document.getElementById(id);
const arr=v=>Array.isArray(v)?v:[];
const obj=v=>v&&typeof v==='object'&&!Array.isArray(v)?v:{};
const str=v=>v==null?'Не указано':typeof v==='string'?v:JSON.stringify(v);
const yesno=v=>v===true?'Да':v===false?'Нет':'Не подтверждено';
const money=v=>typeof v==='number'?`$${v.toFixed(5)}`:'Не возвращена';
const time=v=>typeof v==='number'&&Number.isFinite(v)?`${v.toFixed(v%1?1:0)} с`:'?';
const clock=v=>Number.isFinite(v)?`${String(Math.floor(v/60)).padStart(2,'0')}:${String(Math.floor(v%60)).padStart(2,'0')}`:'?';
const interval=d=>d.source?.kind==='stock'?'Стоковый ролик · целиком':d.source?`${clock(d.source.source_start_sec)}–${clock(d.source.source_end_sec)} исходника`:'Интервал исходника не указан';
function el(tag,text,cls){const n=document.createElement(tag);if(text!=null)n.textContent=str(text);if(cls)n.className=cls;return n}
function pill(parent,text,cls=''){parent.append(el('span',text,'pill '+cls))}
function para(parent,text,cls=''){parent.append(el('p',text,cls))}
function list(parent,items){if(!items.length){para(parent,'Не указаны.','muted');return}const ul=el('ul');for(const v of items)ul.append(el('li',v));parent.append(ul)}
const video=$('video');
let data,r,m,a,review,filter='all',current=0,downloadUrls=[];
video.addEventListener('error',()=>{$('video-error').hidden=false});
function seek(v){if(typeof v==='number'&&Number.isFinite(v)){video.currentTime=Math.max(0,Math.min(v,data.duration));video.scrollIntoView({behavior:'smooth',block:'center'})}}
function timeButton(item){const b=el('button',`${time(item.start_sec)} → ${time(item.end_sec)}`,'time');b.addEventListener('click',()=>seek(item.start_sec));return b}

function renderScenes(){
 const target=$('scenes');target.replaceChildren();
 for(const scene of arr(a.scenes)){
  const s=obj(scene),n=el('div',null,'scene'),heading=el('h3',s.id||'Сцена');
  heading.append(timeButton(s));n.append(heading);if(s.location)pill(n,s.location);
  para(n,s.summary);if(s.boundary_reason)para(n,`Граница сцены: ${s.boundary_reason}`,'muted');
  for(const event of arr(s.events)){
   const e=obj(event);if(filter!=='all'&&e.status!==filter)continue;
   const box=el('div',null,'event');box.append(timeButton(e));
   pill(box,e.status==='inferred'?'Интерпретация':e.status==='observed'?'Наблюдаемый факт (оценка модели)':'Статус не указан',e.status==='inferred'?'warn':'');
   para(box,e.description);if(arr(e.character_ids).length)para(box,`Персонажи: ${e.character_ids.join(', ')}`,'muted');
   for(const evidence of arr(e.evidence)){const x=obj(evidence);para(box,`${x.modality==='audio'?'Аудио':x.modality==='visual'?'Видео':str(x.modality)} · ${time(x.timestamp_sec)} · ${str(x.description)}`,'evidence')}
   n.append(box);
  }
  for(const dialogue of arr(s.dialogues)){
   const d=obj(dialogue),q=el('div',null,'quote');q.append(timeButton(d));
   para(q,`${d.speaker_id||'Говорящий неизвестен'}: ${d.text||''}`);n.append(q);
  }
  target.append(n);
 }
 if(!arr(a.scenes).length)para(target,'Сцены отсутствуют. Исходный ответ сохранён ниже.','muted');
}

function download(label,value,filename,type='application/json'){
 const url=URL.createObjectURL(new Blob([typeof value==='string'?value:JSON.stringify(value,null,2)],{type}));
 downloadUrls.push(url);const link=el('a',label);link.href=url;link.download=filename;
 if($('downloads').childNodes.length)$('downloads').append(document.createTextNode(' · '));
 $('downloads').append(link);
}

function render(index){
 current=index;data=experiments[index];r=data.result;m=r.metadata||{};a=obj(r.parsed_json);review=data.review;
 video.pause();filter='all';
 for(const id of ['badges','stats','summary','meta','characters','timeline','conclusions','checks','limitations','downloads','source-note'])$(id).replaceChildren();
 for(const url of downloadUrls)URL.revokeObjectURL(url);downloadUrls=[];
 for(const details of document.querySelectorAll('#selected-report details'))details.open=false;
 for(const b of document.querySelectorAll('[data-filter]'))b.classList.toggle('active',b.dataset.filter==='all');
 $('experiment-choice').value=String(index);
 $('previous-experiment').disabled=index===0;$('next-experiment').disabled=index===experiments.length-1;
 $('selected-title').textContent=`Эксперимент ${data.id} · ${data.title}`;
 $('selected-interval').textContent=interval(data);
 $('video-title').textContent=data.title;
 $('video-caption').textContent=`${interval(data)}. Видео встроено в HTML. Все таймкоды ниже отсчитываются от начала выбранного ${data.duration.toFixed(0)}-секундного файла. Нажмите на время события, чтобы перейти к нему.`;
 $('video-error').hidden=true;video.src=data.video_url;video.load();
 $('video-download').href=data.video_url;$('video-download').download=m.video_filename||'video.mp4';
 pill($('badges'),`Прогонов: ${experiments.length}`);pill($('badges'),m.returned_model||m.requested_model);
 pill($('badges'),r.error?'Ошибка запроса или разбора':'JSON получен',r.error?'error':'good');
 for(const [value,label]of [[`${data.duration.toFixed(0)} с`,'Длительность видео'],[typeof m.elapsed_seconds==='number'?`${m.elapsed_seconds.toFixed(1)} с`:'—','Время запроса'],[money(m.cost_usd),'Стоимость API, USD'],[`${review.scene_count} / ${review.event_count}`,'Сцен / событий']]){
  const n=el('div',null,'stat');n.append(el('b',value),el('span',label));$('stats').append(n);
 }
 para($('summary'),a.summary||'Модель не вернула доступное краткое описание.');
 const metadata=[['Модель',m.returned_model||m.requested_model],['Провайдер в ответе API',m.returned_provider],['Запрошенный провайдер',m.requested_provider],['Дата и время (Москва)',new Date(m.started_at).toLocaleString('ru-RU',{timeZone:'Europe/Moscow'})],['Аудиодорожка файла',data.has_audio?'Есть (проверено ffprobe)':'Нет'],['Аудио доступно — оценка модели',yesno(a.audio_available)],['Обработка аудио независимо подтверждена',yesno(m.audio_processing_confirmed)],['Имя файла',m.video_filename],['SHA-256 промпта',m.prompt_sha256]];
 for(const [key,value]of metadata)$('meta').append(el('dt',key),el('dd',value));
 for(const character of arr(a.characters)){
  const c=obj(character),n=el('div',null,'person');n.append(el('h3',`${str(c.id)} · ${c.name||'Имя неизвестно'}`));
  para(n,c.visual_description);if(c.name_evidence)para(n,c.name_evidence,'muted');$('characters').append(n);
 }
 if(!arr(a.characters).length)para($('characters'),'Персонажи не извлечены.','muted');
 renderScenes();
 let cursor=0;
 for(const scene of arr(a.scenes)){
  const s=obj(scene);if(typeof s.start_sec!=='number'||typeof s.end_sec!=='number'||s.end_sec<=s.start_sec)continue;
  if(s.start_sec>cursor){const gap=el('span');gap.style.flex=String(s.start_sec-cursor);$('timeline').append(gap)}
  const b=el('button',s.id);b.style.flex=String(s.end_sec-s.start_sec);b.title=`${s.id}: ${time(s.start_sec)}–${time(s.end_sec)}`;
  b.addEventListener('click',()=>seek(s.start_sec));$('timeline').append(b);cursor=Math.max(cursor,s.end_sec);
 }
 const c=$('conclusions');
 if(r.error){pill(c,'Прогон завершился ошибкой','error');para(c,r.error)}
 else{pill(c,'Технический прогон успешен','good');para(c,`API принял видео целиком и вернул JSON: ${review.scene_count} сцен, ${review.event_count} событий, ${review.character_count} персонажей. Это результат одного запроса.`)}
 para(c,typeof m.cost_usd==='number'?`Фактически возвращённая стоимость — ${money(m.cost_usd)}; время запроса — ${Number(m.elapsed_seconds).toFixed(1)} с. По одному фрагменту нельзя оценить стоимость полнометражного фильма.`:'Стоимость API не вернул; она не рассчитывалась по тарифам.');
 if(arr(data.previous_attempts).length){pill(c,'Была повторная попытка','warn');para(c,'Для этого фрагмента с разрешения пользователя выполнялись отдельные повторные запросы. Все предыдущие попытки сохранены ниже; неизвестная стоимость не включена в сумму известных расходов.');}
 if(r.response?.error?.message)para(c,r.response.error.message);
 if(r.json_parse_mode==='markdown_fence'){
  pill(c,'JSON внутри Markdown-блока','warn');
  para(c,r.postprocessing?.original_error?'Первоначальный CLI завершился ошибкой строгого разбора. Markdown-обёртка снята локально из сохранённого ответа. Дополнительного запроса не было.':'Модель вернула JSON внутри Markdown-блока. CLI снял только внешнюю обёртку и разобрал JSON. Оригинальный текст сохранён без изменений.');
  para(c,'Формат «только JSON» модель не соблюла.');
 }
 const caveat=el('div',null,'check');para(caveat,'Качество содержания пока не измерено.');
 para(caveat,'Названия событий, реплики и таймкоды — утверждения модели. Ground truth и полной ручной сверки с видео нет; precision/recall и точность времени не рассчитаны.','muted');c.append(caveat);
 para(c,'Следующий шаг: проверить действия, идентичность персонажей, реплики и границы сцен. Наличие аудиодорожки и ответ audio_available не доказывают, что провайдер обработал звук.');
 if(review.issues.length)list($('checks'),review.issues);
 else{pill($('checks'),'Проверенные структурные условия соблюдены','good');para($('checks'),'Проверены числовые границы сцен и событий, покрытие фрагмента сценами, ссылки на персонажей и повторяющиеся идентификаторы персонажей. Это не полная проверка схемы и не оценка достоверности.','muted')}
 list($('limitations'),arr(a.limitations));
 $('parsed').textContent=JSON.stringify(r.parsed_json,null,2);$('model-text').textContent=r.raw_model_text||'Текст модели отсутствует.';
 $('usage').textContent=JSON.stringify(m,null,2);$('raw').textContent=r.raw_response||'Ответ API не получен.';
 download('Оригинальный результат',data.original_result,`experiment-${data.id}-original.json`);
 download('Разобранный результат',r,`experiment-${data.id}-parsed.json`);
 download('Проверки структуры',review,`experiment-${data.id}-review.json`);
 download('Промпт',data.prompt,`experiment-${data.id}-prompt.txt`,'text/plain;charset=utf-8');
 $('previous-attempts-box').hidden=!arr(data.previous_attempts).length;
 $('previous-attempts').textContent=JSON.stringify(data.previous_attempts||[],null,2);
 if(arr(data.previous_attempts).length)download('Предыдущие попытки',data.previous_attempts,`experiment-${data.id}-previous-attempts.json`);
 $('source-note').textContent=data.source?`${data.source.credit} · ${data.source.license} · ${data.source.license_url}. ${data.source.changes}`:'Источник и лицензия не указаны в манифесте видео.';
}

function calibrate(entries){
 const samples=entries.filter(e=>!e.result.error&&e.result.response?.status==='completed'&&Number.isFinite(e.duration)&&e.duration>0&&Number.isFinite(e.result.metadata?.cost_usd)&&e.result.metadata.cost_usd>=0&&Number.isFinite(e.result.metadata?.elapsed_seconds)&&e.result.metadata.elapsed_seconds>=0);
 if(!samples.length)throw new Error('Нет успешных прогонов с известной стоимостью, временем и длительностью.');
 const groups=new Set(samples.map(e=>{const m=e.result.metadata;return JSON.stringify([m.returned_model||m.requested_model,m.prompt_sha256,m.requested_provider])}));
 if(groups.size!==1)throw new Error('В коллекции разные модели, промпты или запрошенные провайдеры. Для оценки нужна однородная группа прогонов.');
 const totalMinutes=samples.reduce((n,e)=>n+e.duration/60,0);
 const costRates=samples.map(e=>e.result.metadata.cost_usd/(e.duration/60));
 const timeRates=samples.map(e=>e.result.metadata.elapsed_seconds/(e.duration/60));
 return {samples,totalMinutes,costPerMinute:samples.reduce((n,e)=>n+e.result.metadata.cost_usd,0)/totalMinutes,secondsPerMinute:samples.reduce((n,e)=>n+e.result.metadata.elapsed_seconds,0)/totalMinutes,costMin:Math.min(...costRates),costMax:Math.max(...costRates),timeMin:Math.min(...timeRates),timeMax:Math.max(...timeRates)};
}

function estimateWorkload(basis,count,minutes){
 if(!Number.isSafeInteger(count)||count<0)throw new Error('Количество фильмов должно быть целым неотрицательным числом.');
 if(!Number.isFinite(minutes)||minutes<1)throw new Error('Средняя длительность должна быть не меньше одной минуты.');
 const totalMinutes=count*minutes;
 const estimate={count,minutes,totalMinutes,totalCost:totalMinutes*basis.costPerMinute,totalSeconds:totalMinutes*basis.secondsPerMinute,filmCost:minutes*basis.costPerMinute,filmSeconds:minutes*basis.secondsPerMinute,costMin:totalMinutes*basis.costMin,costMax:totalMinutes*basis.costMax,timeMin:totalMinutes*basis.timeMin,timeMax:totalMinutes*basis.timeMax};
 if(!Object.values(estimate).every(Number.isFinite))throw new Error('Слишком большой объём для расчёта. Уменьшите значения.');
 return estimate;
}

function durationLabel(seconds){
 let remaining=Math.round(seconds);const days=Math.floor(remaining/86400);remaining%=86400;
 const hours=Math.floor(remaining/3600);remaining%=3600;const minutes=Math.floor(remaining/60),secs=remaining%60;
 const parts=[];if(days)parts.push(`${days} д`);if(hours)parts.push(`${hours} ч`);if(minutes)parts.push(`${minutes} мин`);if(!days&&(secs||!parts.length))parts.push(`${secs} с`);
 return parts.join(' ');
}

let calibration;
function renderCalculator(){
 $('calc-stats').replaceChildren();$('calc-explanation').replaceChildren();$('calc-range').replaceChildren();
 try{
  if(calibration.error)throw new Error(calibration.error);
  if(!$('film-count').value.trim()||!$('film-minutes').value.trim())throw new Error('Заполните количество фильмов и среднюю длительность.');
  const e=estimateWorkload(calibration,Number($('film-count').value),Number($('film-minutes').value));
  $('calc-error').hidden=true;$('calc-output').hidden=false;
  for(const [value,label]of [[`≈ $${e.totalCost.toFixed(2)}`,'Бюджет всей партии, USD'],[`≈ ${durationLabel(e.totalSeconds)}`,'Время всей партии, последовательно'],[`${(e.totalMinutes/60).toLocaleString('ru-RU',{maximumFractionDigits:1})} ч`,'Общая длительность видео'],[`≈ ${durationLabel(e.filmSeconds)}`,'Время обработки одного среднего фильма']]){
   const card=el('div',null,'stat');card.append(el('b',value),el('span',label));$('calc-stats').append(card);
  }
  para($('calc-explanation'),`${e.count.toLocaleString('ru-RU')} фильмов × ${e.minutes.toLocaleString('ru-RU')} мин = ${e.totalMinutes.toLocaleString('ru-RU')} минут видео. Приблизительно $${e.filmCost.toFixed(2)} за один средний фильм.`);
  para($('calc-explanation'),`Измеренная база: $${calibration.costPerMinute.toFixed(5)} и ${calibration.secondsPerMinute.toFixed(2)} с обработки на минуту видео.`,'muted');
  para($('calc-range'),'Разброс по отдельным прогонам');
  para($('calc-range'),`Если применить самую низкую и высокую наблюдавшиеся ставки: $${e.costMin.toFixed(2)}–$${e.costMax.toFixed(2)} и ${durationLabel(e.timeMin)}–${durationLabel(e.timeMax)} на всю партию.`);
  para($('calc-range'),'Это сценарии по коротким фрагментам, а не доверительный интервал и не гарантированный минимум или максимум.','muted');
 }catch(error){$('calc-error').textContent=error.message;$('calc-error').hidden=false;$('calc-output').hidden=true}
}

function updateCalibration(){
 const scope=$('calibration-scope').value;
 const candidates=experiments.filter(e=>scope==='all'||e.source?.kind===scope);
 try{calibration=calibrate(candidates)}catch(error){calibration={error:error.message}}
 $('calc-basis').replaceChildren();$('calc-measurements').replaceChildren();
if(!calibration.error){
 const m=calibration.samples[0].result.metadata;
 para($('calc-basis'),`${calibration.samples.length} успешных прогонов, ${calibration.totalMinutes.toLocaleString('ru-RU')} минуты видео. Модель: ${m.returned_model||m.requested_model}. Запрошенный провайдер: ${m.requested_provider||'не указан'}. Промпт одинаковый.`);
 if(calibration.samples.length!==candidates.length)para($('calc-basis'),'Прогоны с ошибками или отсутствующей стоимостью/временем исключены из расчёта.','muted');
 for(const sample of calibration.samples){const row=el('tr');for(const value of [sample.id,`${sample.duration.toFixed(0)} с`,money(sample.result.metadata.cost_usd),`${sample.result.metadata.elapsed_seconds.toFixed(2)} с`])row.append(el('td',value));$('calc-measurements').append(row)}
}else para($('calc-basis'),calibration.error);
renderCalculator();
}
for(const id of ['film-count','film-minutes'])$(id).addEventListener('input',renderCalculator);
$('calibration-scope').addEventListener('change',updateCalibration);
updateCalibration();

function selectTab(index){
 const isCalculator=index===1;
 $('selected-report').hidden=isCalculator;$('calculator-panel').hidden=!isCalculator;
 for(const [i,b]of [...$('experiment-tabs').children].entries()){b.setAttribute('aria-selected',String(i===index));b.tabIndex=i===index?0:-1}
 if(!isCalculator){render(current);return}
 video.pause();
 $('badges').replaceChildren();pill($('badges'),'Калькулятор');pill($('badges'),'Без API-запросов','good');
}

function bindTab(button,index){
 button.addEventListener('click',()=>selectTab(index));
 button.addEventListener('keydown',event=>{
  const count=2;
  let next;if(event.key==='ArrowRight')next=(index+1)%count;else if(event.key==='ArrowLeft')next=(index+count-1)%count;else if(event.key==='Home')next=0;else if(event.key==='End')next=count-1;else return;
  event.preventDefault();selectTab(next);$('experiment-tabs').children[next].focus();
 });
}

for(const b of document.querySelectorAll('[data-filter]'))b.addEventListener('click',()=>{
 filter=b.dataset.filter;for(const x of document.querySelectorAll('[data-filter]'))x.classList.toggle('active',x===b);renderScenes();
});
const groups=new Map();
for(const [index,d]of experiments.entries()){
 const groupName=d.source?.kind==='stock'?'Pexels · стоковые ролики':d.title;
 if(!groups.has(groupName)){const group=el('optgroup');group.label=groupName;groups.set(groupName,group);$('experiment-choice').append(group)}
 const option=el('option',`${d.id} · ${d.title} · ${interval(d)} · ${d.duration.toFixed(0)} с${d.result.error?' · Ошибка запроса':''}`);option.value=String(index);groups.get(groupName).append(option);
}
$('experiment-choice').addEventListener('change',event=>render(Number(event.target.value)));
$('previous-experiment').addEventListener('click',()=>{if(current>0)render(current-1)});
$('next-experiment').addEventListener('click',()=>{if(current<experiments.length-1)render(current+1)});
const resultsTab=el('button',null,'experiment-tab');resultsTab.type='button';resultsTab.id='results-tab';resultsTab.setAttribute('role','tab');resultsTab.setAttribute('aria-controls','selected-report');resultsTab.append(el('strong',`Результаты · ${experiments.length} роликов`),el('span','Видео, персонажи, сцены и исходные ответы'));bindTab(resultsTab,0);$('experiment-tabs').append(resultsTab);
const calculatorTab=el('button',null,'experiment-tab');calculatorTab.type='button';calculatorTab.id='calculator-tab';calculatorTab.setAttribute('role','tab');calculatorTab.setAttribute('aria-controls','calculator-panel');
calculatorTab.append(el('strong','Калькулятор'),el('span','Стоимость в USD и время обработки'),el('span','Количество фильмов × средняя длительность'));bindTab(calculatorTab,1);$('experiment-tabs').append(calculatorTab);
const costs=experiments.flatMap(e=>[e.result.metadata?.cost_usd,...arr(e.previous_attempts).map(p=>p.metadata?.cost_usd)]),known=costs.filter(c=>typeof c==='number');
const total=known.length?`Сумма ${known.length===costs.length?'всех запросов':'известных расходов'}: $${known.reduce((a,b)=>a+b,0).toFixed(6)}.${known.length<costs.length?' Есть попытки с неизвестной стоимостью.':''}`:'Стоимость не возвращена.';
const samePrompt=new Set(experiments.map(e=>e.result.metadata?.prompt_sha256)).size===1;
$('collection-summary').textContent=`Роликов: ${experiments.length}. С результатом: ${experiments.filter(e=>!e.result.error).length}. ${total} ${samePrompt?'Одинаковый промпт во всех прогонах.':'Промпты различаются.'} Все видео встроены в HTML.`;
selectTab(0);
</script></body></html>'''


def load_experiment(result_path, video_path, experiment_id=None, previous_results=None, embed_video=True):
    result_path, video_path = Path(result_path), Path(video_path)
    result = json.loads(result_path.read_text(encoding="utf-8"))
    probe = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type",
        "-of", "json", str(video_path)], text=True))
    duration = float(probe["format"]["duration"])
    metadata = result.get("metadata", {})
    video_bytes = video_path.read_bytes()
    if metadata.get("video_sha256") != hashlib.sha256(video_bytes).hexdigest():
        raise ValueError(f"Хеш видео не совпадает с результатом: {result_path}")
    output = result_path.parent
    prompt_path = output / "prompt.txt"
    if not prompt_path.exists():
        prompt_path = Path(__file__).parent / "prompts/video_analysis.txt"
    prompt = prompt_path.read_bytes()
    if metadata.get("prompt_sha256") != hashlib.sha256(prompt).hexdigest():
        raise ValueError(f"Хеш промпта не совпадает с результатом: {result_path}")
    review = inspect_analysis(result.get("parsed_json"), duration)
    (output / "prompt.txt").write_bytes(prompt)
    (output / "review.json").write_text(json.dumps(review, ensure_ascii=False, indent=2) + "\n")
    source = None
    for manifest_name, kind in [("film-clips-manifest.json", "film"), ("stock-clips-manifest.json", "stock")]:
        manifest_path = video_path.parent / manifest_name
        if manifest_path.exists():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            match = next((clip for clip in manifest["clips"] if clip["filename"] == video_path.name), None)
            if match:
                source = {**match, "kind": kind}
                break
    original_path = result_path if previous_results else output / "result.json"
    original = json.loads(original_path.read_text(encoding="utf-8")) if original_path.exists() else result
    return {"id": experiment_id or output.name.removeprefix("experiment-"),
            "title": (source.get("title") or source.get("film")) if source else video_path.stem,
            "source": source, "result": result, "original_result": original,
            "previous_attempts": [json.loads(Path(path).read_text(encoding="utf-8")) for path in (previous_results or [])],
            "review": review, "duration": duration,
            "has_audio": any(s.get("codec_type") == "audio" for s in probe["streams"]),
            "video_url": ("data:video/mp4;base64," + base64.b64encode(video_bytes).decode("ascii")) if embed_video else None,
            "prompt": prompt.decode("utf-8")}


def render_html(experiments):
    data = json.dumps({"experiments": experiments}, ensure_ascii=False).replace("<", "\\u003c")
    return HTML.replace("__DATA__", data)


def main():
    parser = argparse.ArgumentParser(description="Создать локальный HTML-отчёт без запросов к API")
    parser.add_argument("result", type=Path, nargs="?")
    parser.add_argument("--video", type=Path)
    parser.add_argument("--collection", type=Path, help="JSON со списком прогонов; пути относительно этого файла")
    parser.add_argument("--output", type=Path, help="HTML-файл для одного или нескольких прогонов")
    args = parser.parse_args()
    if args.collection:
        if args.result or args.video:
            parser.error("--collection используется отдельно от result и --video")
        config = json.loads(args.collection.read_text(encoding="utf-8"))
        entries = config.get("experiments")
        if not isinstance(entries, list) or not entries:
            parser.error("В коллекции нужен непустой массив experiments")
        ids = [entry["id"] for entry in entries]
        if len(set(ids)) != len(ids):
            parser.error("Идентификаторы экспериментов должны быть уникальными")
        base = args.collection.parent
        experiments = [load_experiment(base / entry["result"], base / entry["video"], entry["id"],
                                       [base / path for path in entry.get("previous_results", [])])
                       for entry in entries]
        output = args.output or base / "report.html"
    else:
        if not args.result or not args.video:
            parser.error("Укажите result и --video либо --collection")
        experiments = [load_experiment(args.result, args.video)]
        output = args.output or args.result.parent / "report.html"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render_html(experiments), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
