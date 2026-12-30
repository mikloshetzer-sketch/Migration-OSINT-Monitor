"use strict";

/* =====================================================
   SOCIAL MEDIA INTELLIGENCE
   Dashboard V12.0
   Analysis engine V11.0
   ===================================================== */

const CONFIG = {
  dataUrl: "./bot-coordination.json",
  refreshInterval: 300000,
  storageKey: "migration-coordination-language"
};

const COLORS = {
  navy: "#073a58",
  blue: "#1199d3",
  lightBlue: "#75c7e9",
  purple: "#7957d5",
  orange: "#e78a00",
  green: "#21a96b",
  red: "#d94a45",
  gray: "#a9bac5",
  line: "#d9e5eb"
};

const PLATFORM_COLORS = {
  x: "#263746",
  reddit: "#f26b38",
  telegram: "#1199d3",
  mastodon: "#7957d5",
  facebook: "#1877f2"
};

const PALETTE = [
  "#1199d3",
  "#7957d5",
  "#e78a00",
  "#21a96b",
  "#d94a45",
  "#0b4e6d",
  "#75c7e9",
  "#c89500",
  "#91a5b0"
];

const TOPICS = {
  migration_routes: [
    "Migrációs útvonalak",
    "Migration routes"
  ],
  border_security: [
    "Határbiztonság",
    "Border security"
  ],
  human_smuggling: [
    "Embercsempészet",
    "Human smuggling"
  ],
  migration_policy: [
    "Migrációs politika",
    "Migration policy"
  ],
  humanitarian_situation: [
    "Humanitárius helyzet",
    "Humanitarian situation"
  ],
  security_related: [
    "Biztonsági kérdések",
    "Security-related topics"
  ],
  pro_migration_messaging: [
    "Migrációt támogató üzenetek",
    "Pro-migration messaging"
  ],
  anti_migration_messaging: [
    "Migrációellenes üzenetek",
    "Anti-migration messaging"
  ],
  verification_related: [
    "Információellenőrzés",
    "Verification-related topics"
  ]
};

let language = "hu";
let DATA = null;
let FACEBOOK_SAMPLE = null;
let facebookSampleLoading = false;
const FB_LANGUAGES = ["en","ru","ar","fr","es","other","unknown"];
const fbCount = n => Number.isSafeInteger(n) && n >= 0;
function parseFacebookSample(d) {
  const x = d?.latest;
  if (d?.schema_version !== 1 || d.platform !== "facebook" ||
      d.status !== "OK" || d.aggregation_scope !== "bounded_sample" ||
      d.representative_sample !== false || x?.schema_version !== 1 ||
      x.platform !== "facebook" || x.mode !== "collect" || x.status !== "OK" ||
      x.aggregation_scope !== "bounded_sample" || x.representative_sample !== false ||
      !Number.isFinite(Date.parse(x.generated_at)) ||
      !fbCount(x.rows_received) || !fbCount(x.usable_text_rows) ||
      !fbCount(x.migration_keyword_matches) ||
      x.migration_keyword_matches > x.usable_text_rows || x.usable_text_rows > x.rows_received ||
      !fbCount(x.sample_window_days) || x.sample_window_days < 1 ||
      !FB_LANGUAGES.every(k => fbCount(x.language_estimates?.[k])) ||
      FB_LANGUAGES.reduce((sum,k)=>sum+x.language_estimates[k],0) !== x.migration_keyword_matches) return null;
  return {at:x.generated_at, matches:x.migration_keyword_matches, usable:x.usable_text_rows,
          received:x.rows_received, days:x.sample_window_days, languages:{...x.language_estimates}};
}
function facebookSampleLabel() {return tr("Facebook (minta)", "Facebook (sample)");}
function facebookSampleNote() {
  const f=FACEBOOK_SAMPLE;
  return f ? tr(
    "Facebook: "+num(f.matches)+" migrációs kulcsszó-találat / "+num(f.usable)+" értékelhető szöveg ("+num(f.received)+" rekord), "+f.days+" napos forrásablak; mintavétel: "+formatDate(f.at)+". Nem azonos lefedettségű vagy besorolású a többi platformmal; nem része a közös összesítésnek.",
    "Facebook: "+num(f.matches)+" migration keyword matches / "+num(f.usable)+" usable texts ("+num(f.received)+" records), "+f.days+"-day source window; sampled: "+formatDate(f.at)+". Different coverage and classification; excluded from common totals."
  ) : tr("Facebook-minta nem elérhető; ez nem nulla aktivitás.", "Facebook sample unavailable; this is not zero activity.");
}
async function loadFacebookSample() {
  if (facebookSampleLoading) return;
  facebookSampleLoading=true;
  try {
    const r=await fetch("./facebook-aggregate.json",{cache:"no-cache",signal:AbortSignal.timeout(15000)});
    FACEBOOK_SAMPLE=r.ok ? parseFacebookSample(await r.json()) : null;
  } catch(e) { FACEBOOK_SAMPLE=null; }
  finally {
    facebookSampleLoading=false;
    if(DATA) renderPlatforms(DATA);
    if(REGIONAL) renderRegional();
  }
}
let loading = false;
let lastError = null;

const charts = {};

/* =====================================================
   BASIC HELPERS
   ===================================================== */

const $ = id => document.getElementById(id);

function tr(hu, en) {
  return language === "hu" ? hu : en;
}

function locale() {
  return language === "hu" ? "hu-HU" : "en-GB";
}

function validNumber(value) {
  return typeof value === "number" &&
    Number.isFinite(value);
}

function num(value, decimals = 0) {

  if (!validNumber(value)) return "—";

  return new Intl.NumberFormat(locale(), {
    maximumFractionDigits: decimals
  }).format(value);
}

function pct(value, decimals = 2) {

  if (!validNumber(value)) return "—";

  return `${num(value, decimals)}%`;
}

function signedPct(value) {

  if (!validNumber(value)) return "—";

  return `${value > 0 ? "+" : ""}${pct(value)}`;
}

function ratio(a, b, multiplier = 100) {

  if (!validNumber(a) ||
      !validNumber(b) ||
      b <= 0) return null;

  return a / b * multiplier;
}

function sum(values) {

  return values.reduce(
    (total, value) =>
      total + (validNumber(value) ? value : 0),
    0
  );
}

function formatDate(value) {

  if (!value) return "—";

  const date = new Date(value);

  if (Number.isNaN(date.getTime())) return "—";

  return new Intl.DateTimeFormat(locale(), {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    timeZone: "UTC"
  }).format(date) + " UTC";
}

function platformName(value) {

  const key = String(value || "").toLowerCase();

  const names = {
    x: "X",
    reddit: "Reddit",
    telegram: "Telegram",
    mastodon: "Mastodon",
    facebook: "Facebook"
  };

  return names[key] || String(value || "—");
}

function platformColor(value) {

  return PLATFORM_COLORS[
    String(value).toLowerCase()
  ] || COLORS.gray;
}

function topicName(key) {

  return TOPICS[key]
    ? TOPICS[key][language === "hu" ? 0 : 1]
    : String(key).replaceAll("_", " ");
}

function yesNo(value) {

  if (value === true) return tr("Igen", "Yes");
  if (value === false) return tr("Nem", "No");

  return "—";
}

function setText(id, value) {

  const element = $(id);

  if (element) {
    element.textContent =
      value === null || value === undefined
        ? "—"
        : String(value);
  }
}

function setNum(id, value, decimals = 0) {

  setText(id, num(value, decimals));
}

function lagText(seconds) {

  if (!validNumber(seconds)) return "—";

  if (seconds < 60) {
    return `${num(seconds, 1)} ${tr("mp", "s")}`;
  }

  const minutes = Math.floor(seconds / 60);
  const rest = Math.round(seconds % 60);

  return `${num(minutes)} ${tr("p", "m")} ` +
    `${rest} ${tr("mp", "s")}`;
}

function entries(object) {

  return Object.entries(object || {});
}

function sortedEntries(object) {

  return entries(object).sort(
    (a, b) => String(a[0]).localeCompare(String(b[0]))
  );
}

function rankedEntries(object) {

  return entries(object).sort(
    (a, b) => b[1] - a[1]
  );
}

/* =====================================================
   LANGUAGE
   ===================================================== */

function initializeLanguage() {

  try {

    const saved = localStorage.getItem(
      CONFIG.storageKey
    );

    if (saved === "hu" || saved === "en") {
      language = saved;
    }

  } catch (error) {

    console.warn("Language storage unavailable.");

  }

  applyLanguage();
}

function applyLanguage() {

  document.documentElement.lang = language;

  document.querySelectorAll("[data-hu][data-en]")
    .forEach(element => {

      element.textContent =
        element.dataset[language];

    });

  ["hu", "en"].forEach(code => {

    const button = $(
      code === "hu" ? "langHu" : "langEn"
    );

    if (!button) return;

    button.classList.toggle(
      "active",
      language === code
    );

    button.setAttribute(
      "aria-pressed",
      String(language === code)
    );

  });

  if (DATA) renderDashboard();
  renderRegional();

  if (lastError) showError(lastError);

  updateStatus();
}

function changeLanguage(value) {

  if (!["hu", "en"].includes(value)) return;

  language = value;

  try {

    localStorage.setItem(
      CONFIG.storageKey,
      language
    );

  } catch (error) {

    console.warn("Language could not be saved.");

  }

  applyLanguage();
}

/* =====================================================
   TABLE RENDERING
   Safe text-only rendering
   ===================================================== */

function renderTable(id, headers, rows) {

  const container = $(id);

  if (!container) return;

  container.replaceChildren();

  if (!rows.length) {

    const empty = document.createElement("div");

    empty.className = "empty-state";

    empty.textContent = tr(
      "Nincs megjeleníthető adat.",
      "No data available."
    );

    container.appendChild(empty);

    return;
  }

  const table = document.createElement("table");
  const thead = document.createElement("thead");
  const tbody = document.createElement("tbody");

  const headerRow = document.createElement("tr");

  headers.forEach(header => {

    const th = document.createElement("th");

    th.textContent = header;
    th.scope = "col";

    headerRow.appendChild(th);

  });

  thead.appendChild(headerRow);

  rows.forEach(row => {

    const trElement = document.createElement("tr");

    row.forEach(value => {

      const td = document.createElement("td");

      td.textContent =
        value === null || value === undefined
          ? "—"
          : String(value);

      if (typeof value === "number") {
        td.classList.add("numeric");
      }

      trElement.appendChild(td);

    });

    tbody.appendChild(trElement);

  });

  table.append(thead, tbody);

  container.appendChild(table);
}

/* =====================================================
   DYNAMIC KPI CARDS
   ===================================================== */

function renderKpis(id, items) {

  const container = $(id);

  if (!container) return;

  container.replaceChildren();

  items.forEach(item => {

    const card = document.createElement("article");

    card.className = "kpi-card";

    if (item.accent) {

      card.classList.add(
        `accent-${item.accent}`
      );

    }

    const label = document.createElement("span");
    const value = document.createElement("strong");

    label.textContent = item.label;
    value.textContent = item.value ?? "—";

    card.append(label, value);

    if (item.detail) {

      const detail = document.createElement("small");

      detail.textContent = item.detail;

      card.appendChild(detail);

    }

    container.appendChild(card);

  });
}

/* =====================================================
   CHART HELPERS
   ===================================================== */

function destroyChart(id) {

  if (charts[id]) {

    charts[id].destroy();

    delete charts[id];

  }
}

function chartDataset(label, values, color, extra = {}) {

  return {
    label,
    data: values,
    backgroundColor: color,
    borderColor: color,
    borderWidth: 1,
    borderRadius: 5,
    ...extra
  };
}

function createChart(id, type, labels, datasets, extra = {}) {

  const canvas = $(id);

  if (!canvas) return;

  destroyChart(id);

  if (typeof Chart === "undefined") {

    console.warn("Chart.js is unavailable.");

    return;
  }

  const circular = [
    "doughnut",
    "pie"
  ].includes(type);

  const horizontal = extra.indexAxis === "y";

  const baseOptions = {
    responsive: true,
    maintainAspectRatio: false,
    animation: false,

    interaction: {
      mode: "nearest",
      intersect: false
    },

    plugins: {

      legend: {
        display: datasets.length > 1 || circular,
        position: "bottom",
        labels: {
          color: COLORS.navy,
          usePointStyle: true,
          boxWidth: 9,
          padding: 14,
          font: { size: 11 }
        }
      },

      tooltip: {
        backgroundColor: COLORS.navy,
        padding: 12
      }

    }
  };

  if (!circular) {

    baseOptions.scales = {

      x: {
        beginAtZero: horizontal,
        grid: {
          display: horizontal,
          color: COLORS.line
        },
        ticks: {
          color: COLORS.navy,
          maxTicksLimit: 12,
          font: { size: 11 }
        }
      },

      y: {
        beginAtZero: !horizontal,
        grid: {
          display: !horizontal,
          color: COLORS.line
        },
        ticks: {
          color: COLORS.navy,
          font: { size: 11 }
        }
      }

    };

  }

  charts[id] = new Chart(canvas, {

    type,

    data: {
      labels,
      datasets
    },

    options: {
      ...baseOptions,
      ...extra
    }

  });
}

function barChart(id, labels, values, label, colors, horizontal = false) {

  createChart(
    id,
    "bar",
    labels,
    [
      chartDataset(
        label,
        values,
        colors || COLORS.blue
      )
    ],
    {
      indexAxis: horizontal ? "y" : "x"
    }
  );
}

function lineChart(id, labels, values, label, color = COLORS.blue) {

  createChart(
    id,
    "line",
    labels,
    [
      chartDataset(label, values, color, {
        borderWidth: 2,
        tension: .2,
        pointRadius: 2,
        pointHoverRadius: 5,
        fill: false,
        spanGaps: false
      })
    ]
  );
}

/* =====================================================
   DATA LOADING
   ===================================================== */

function updateStatus() {

  const status = $("dataStatus");

  if (!status) return;

  status.classList.remove(
    "status-ok",
    "status-warning",
    "status-error"
  );

  if (loading) {

    status.textContent = tr(
      "Adatok betöltése...",
      "Loading data..."
    );

  } else if (lastError) {

    status.classList.add("status-error");

    status.textContent = DATA
      ? tr("Korábbi adatok", "Previous data")
      : tr("Adatbetöltési hiba", "Data loading error");

  } else if (DATA) {

    status.classList.add("status-ok");

    status.textContent = tr(
      "Adatok betöltve",
      "Data loaded"
    );

  } else {

    status.textContent = tr(
      "Adatokra vár",
      "Awaiting data"
    );

  }
}

function showError(message) {

  const box = $("errorBox");

  if (!box) return;

  box.hidden = false;

  box.textContent = tr(
    "Az elemzési adatok nem tölthetők be. " +
    "Ellenőrizd a bot-coordination.json fájlt. ",
    "Analysis data could not be loaded. " +
    "Check the bot-coordination.json file. "
  ) + message;

  if (DATA) {

    box.textContent += tr(
      " A korábban betöltött eredmények láthatók.",
      " Previously loaded results remain visible."
    );

  }
}

function validateData(data) {

  if (!data || typeof data !== "object") {

    throw new Error("Invalid JSON object.");

  }

  if (data.schema_version !== "1.0") {

    throw new Error("Unsupported schema version.");

  }

  const required = [
    "analysis_version",
    "total_posts",
    "analyzed_posts",
    "distinct_authors",
    "coordination_signal_groups",
    "recurring_coordination",
    "similar_text_coordination",
    "url_coordination",
    "temporal_activity",
    "priority_network",
    "extended_network",
    "behavior_analysis",
    "narrative_analysis",
    "historical_analysis"
  ];

  required.forEach(key => {

    if (!(key in data)) {

      throw new Error(`Missing field: ${key}`);

    }

  });

  if (data.status !== "SIGNALS_ONLY_NOT_BOT_PROOF") {

    throw new Error("Unexpected analysis status.");

  }

  if (
    !validNumber(data.analyzed_posts) ||
    !validNumber(data.total_posts) ||
    data.analyzed_posts < 0 ||
    data.analyzed_posts > data.total_posts
  ) {

    throw new Error("Invalid post counts.");

  }

  return data;
}

async function loadData() {

  loadRegional();
  loadFacebookSample();
  if (loading) return;

  loading = true;
  lastError = null;

  const refresh = $("refreshButton");

  if (refresh) refresh.disabled = true;

  updateStatus();

  const controller = new AbortController();

  const timeout = setTimeout(
    () => controller.abort(),
    30000
  );

  try {

    const url = new URL(
      CONFIG.dataUrl,
      window.location.href
    );

    url.searchParams.set(
      "t",
      String(Date.now())
    );

    const response = await fetch(url, {

      cache: "no-store",
      signal: controller.signal

    });

    if (!response.ok) {

      throw new Error(`HTTP ${response.status}`);

    }

    const data = await response.json();

    DATA = validateData(data);

    renderDashboard();

    if ($("errorBox")) {

      $("errorBox").hidden = true;

    }

  } catch (error) {

    console.error(error);

    lastError = error.message;

    showError(lastError);

  } finally {

    clearTimeout(timeout);

    loading = false;

    if (refresh) refresh.disabled = false;

    updateStatus();

  }
}

/* =====================================================
   01 - OVERVIEW
   ===================================================== */

function renderOverview(data) {

  const similar = data.similar_text_coordination;
  const recurring = data.recurring_coordination;
  const network = data.extended_network;
  const urls = data.url_coordination;
  const topics = data.narrative_analysis;

  setText(
    "analysisVersion",
    `V${data.analysis_version}`
  );

  setText(
    "referenceDate",
    formatDate(data.reference_at)
  );

  const days = data.parameters?.days ??
    data.analysis_days ??
    data.parameters?.analysis_days;

  setText(
    "analysisPeriod",
    data.analysis_period?.configured_start_date
      ? `${data.analysis_period.configured_start_date} – ${String(data.analysis_period.end_at || "").slice(0,10)}`
      : days === 0 ? tr("Teljes időszak", "Full history")
      : validNumber(days)
      ? `${num(days)} ${tr("nap", "days")}`
      : tr("Nincs megadva", "Not specified")
  );

  setText(
    "timeWindow",
    `${num(data.parameters?.window_minutes)} ` +
    tr("perc", "minutes")
  );

  setText(
    "similarityThreshold",
    validNumber(similar.threshold)
      ? pct(similar.threshold * 100, 0)
      : "—"
  );

  setNum("kpiCollected", data.total_posts);
  setNum("kpiAnalyzed", data.analyzed_posts);
  setNum("kpiAuthors", data.distinct_authors);
  setNum("kpiExact", data.coordination_signal_groups);
  setNum("kpiSimilar", similar.matching_post_pairs);
  setNum("kpiCrossPlatform", data.cross_platform_signals);
  setNum("kpiRecurring", recurring.pair_count);
  setNum("kpiEdges", network.edge_count);
  setNum("kpiNodes", network.node_count);
  setNum("kpiComponents", network.component_count);
  setNum("kpiUrls", urls.shared_url_windows);

  setText(
    "kpiCoverage",
    pct(ratio(
      topics.categorized_posts,
      topics.analyzed_posts
    ))
  );

  renderAnalyticalSummary(data);
}

function renderAnalyticalSummary(data) {

  const container = $("analyticalSummary");

  if (!container) return;

  container.replaceChildren();

  const posts = data.analyzed_platform_counts || {};
  const signals = data.signal_platform_counts || {};

  const rates = entries(posts)
    .filter(([platform, count]) => count > 0)
    .map(([platform, count]) => ({
      platform,
      rate: ratio(signals[platform] || 0, count, 1000)
    }))
    .sort((a, b) => b.rate - a.rate);

  const network = data.extended_network;
  const topics = data.narrative_analysis;

  const coverage = ratio(
    topics.categorized_posts,
    topics.analyzed_posts
  );

  const paragraphs = [

    tr(
      `A rendszer ${num(data.analyzed_posts)} ` +
      `bejegyzést elemzett. ` +
      `${num(data.coordination_signal_groups)} ` +
      `azonos szövegű koordinációs csoportot és ` +
      `${num(data.similar_text_coordination.matching_post_pairs)} ` +
      `hasonló szövegpárt azonosított.`,

      `The system analyzed ${num(data.analyzed_posts)} posts. ` +
      `It identified ${num(data.coordination_signal_groups)} ` +
      `exact text coordination groups and ` +
      `${num(data.similar_text_coordination.matching_post_pairs)} ` +
      `similar text pairs.`
    ),

    tr(
      `A kibővített hálózat ${num(network.edge_count)} ` +
      `kapcsolatot, ${num(network.node_count)} szereplőt és ` +
      `${num(network.component_count)} elkülönülő ` +
      `kapcsolati csoportot tartalmaz.`,

      `The extended network contains ` +
      `${num(network.edge_count)} edges, ` +
      `${num(network.node_count)} nodes and ` +
      `${num(network.component_count)} connected components.`
    ),

    tr(
      `A tematikus besorolás lefedettsége ${pct(coverage)}. ` +
      `A besorolatlan tartalmak nem tekinthetők automatikusan ` +
      `irreleváns bejegyzéseknek.`,

      `Topic classification coverage is ${pct(coverage)}. ` +
      `Uncategorized posts should not automatically ` +
      `be considered irrelevant.`
    )

  ];

  if (rates.length && rates[0].rate > 0) {

    paragraphs.splice(1, 0, tr(

      `A megfigyelt mintában a legmagasabb relatív ` +
      `koordinációs intenzitás a(z) ` +
      `${platformName(rates[0].platform)} platformon látható: ` +
      `${num(rates[0].rate, 2)} jelzés 1000 bejegyzésre.`,

      `The highest relative coordination intensity ` +
      `in the observed sample is on ` +
      `${platformName(rates[0].platform)}: ` +
      `${num(rates[0].rate, 2)} signals per 1,000 posts.`

    ));

  }

  paragraphs.push(tr(

    "Az eredmények koordinációs jelzések, nem bizonyított " +
    "bottevékenységek. Az eltérő mérési egységek nem adhatók össze.",

    "These results are coordination indicators, not proven " +
    "bot activity. Different measurement units must not be added."

  ));

  paragraphs.forEach(text => {

    const p = document.createElement("p");

    p.textContent = text;

    container.appendChild(p);

  });
}

/* =====================================================
   02 - PLATFORM COMPARISON
   ===================================================== */

function renderPlatforms(data) {
  const posts = data.analyzed_platform_counts || {};
  const signals = data.signal_platform_counts || {};
  const platforms = Object.keys(posts);
  const labels = platforms.map(platformName);
  const colors = platforms.map(platformColor);
  const rates = platforms.map(p=>ratio(signals[p] || 0,posts[p],1000));
  const existingFacebook=platforms.some(p=>p.toLowerCase()==="facebook");
  const sample=existingFacebook?null:FACEBOOK_SAMPLE;
  const showFB=!existingFacebook;
  const finalLabels=showFB?[...labels,facebookSampleLabel()]:labels;
  const postLabels=showFB?[...labels,facebookSampleLabel()+" · "+(sample?num(sample.matches):"—")]:labels;
  const analyzed = chartDataset(tr("Elemzett bejegyzések","Analyzed posts"),showFB?[...platforms.map(p=>posts[p]),null]:platforms.map(p=>posts[p]),showFB?[...colors,PLATFORM_COLORS.facebook]:colors);
  const datasets=[analyzed];
  if(showFB) datasets.push(chartDataset(tr("Facebook kulcsszó-találat (minta)","Facebook keyword matches (sample)"),[...platforms.map(()=>null),sample?.matches??null],PLATFORM_COLORS.facebook,{grouped:false}));
  createChart("platformPostsChart","bar",postLabels,datasets);
  barChart("platformRateChart",finalLabels,showFB?[...rates,null]:rates,
    tr("Jelzés / 1000 bejegyzés","Signals / 1,000 posts"),showFB?[...colors,PLATFORM_COLORS.facebook]:colors,true);
  const rows=platforms.map((p,i)=>[platformName(p),num(posts[p]),num(signals[p]||0),num(rates[i],3),pct(ratio(posts[p],data.analyzed_posts))]);
  if(showFB) rows.push([facebookSampleLabel(),sample?num(sample.matches)+" ("+tr("kulcsszó-találat","keyword matches")+")":"—","—","—","—"]);
  renderTable("platformTable",[
    tr("Platform","Platform"),tr("Elemzett bejegyzések / mintatalálatok","Analyzed posts / sample matches"),
    tr("Koordinációs jelzések","Coordination signals"),tr("Jelzés / 1000 bejegyzés","Signals / 1,000 posts"),tr("Minta aránya","Sample share")
  ],rows);
  setText("facebookPlatformNote",showFB?facebookSampleNote():"");
  setText("facebookRateNote",showFB?tr("Facebook: nem mért koordinációs mutató (—), nem nulla.","Facebook: coordination metric not measured (—), not zero."):"");
}

/* =====================================================
   03 - COORDINATION
   ===================================================== */

function renderCoordination(data) {

  const recurring = data.recurring_coordination;
  const similar = data.similar_text_coordination;
  const urls = data.url_coordination;

  const exactDaily = Array.isArray(data.daily_signals)
    ? data.daily_signals
    : [];

  const similarDaily = sortedEntries(
    similar.daily_pair_counts
  );

  lineChart(
    "exactDailyChart",
    exactDaily.map(row => row.date),
    exactDaily.map(row => row.count),
    tr("Azonos szövegcsoportok", "Exact text groups")
  );

  lineChart(
    "similarDailyChart",
    similarDaily.map(row => row[0]),
    similarDaily.map(row => row[1]),
    tr("Hasonló szövegpárok", "Similar text pairs"),
    COLORS.purple
  );

  const distribution = entries(
    recurring.pair_distribution
  ).sort((a, b) => Number(a[0]) - Number(b[0]));

  barChart(
    "recurringChart",
    distribution.map(row => row[0]),
    distribution.map(row => row[1]),
    tr("Szerzőpárok", "Author pairs"),
    COLORS.navy
  );

  renderTable(
    "urlTable",
    [
      tr("Mutató / domain", "Indicator / domain"),
      tr("Érték", "Value")
    ],
    [
      [
        tr("Egyedi beágyazott URL-ek", "Distinct embedded URLs"),
        num(urls.distinct_embedded_urls)
      ],
      [
        tr("Közös URL-időablakok", "Shared URL windows"),
        num(urls.shared_url_windows)
      ],
      [
        tr("Platformközi időablakok", "Cross-platform windows"),
        num(urls.cross_platform_windows)
      ],
      ...rankedEntries(urls.top_domains)
        .map(([domain, count]) => [
          domain,
          num(count)
        ])
    ]
  );

  renderTable(
    "recurringTable",
    [
      "#",
      tr("Platformok", "Platforms"),
      tr("Különböző tartalmak", "Distinct contents"),
      tr("Közös események", "Shared events"),
      tr("Platformközi", "Cross-platform")
    ],
    (recurring.top_pair_patterns || [])
      .map((pattern, i) => [
        i + 1,
        (pattern.platforms || []).map(platformName).join(", "),
        num(pattern.distinct_contents),
        num(pattern.shared_events),
        yesNo(pattern.cross_platform)
      ])
  );
}

/* =====================================================
   04 - EXTENDED NETWORK
   ===================================================== */

function renderNetwork(data) {

  const network = data.extended_network;
  const priority = data.priority_network;

  renderKpis("networkKpis", [

    {
      label: tr("Vizsgált szerzőpárok", "Candidate author pairs"),
      value: num(network.candidate_author_pairs)
    },

    {
      label: tr("Hálózati kapcsolatok", "Network edges"),
      value: num(network.edge_count),
      accent: "blue"
    },

    {
      label: tr("Hálózati szereplők", "Network nodes"),
      value: num(network.node_count)
    },

    {
      label: tr("Kapcsolati csoportok", "Connected components"),
      value: num(network.component_count)
    },

    {
      label: tr("Legnagyobb csoport", "Largest component"),
      value: num(network.largest_component)
    },

    {
      label: tr("Platformközi kapcsolatok", "Cross-platform edges"),
      value: num(network.cross_platform_edges),
      accent: "purple"
    }

  ]);

  const platforms = rankedEntries(
    network.platform_edges
  );

  barChart(
    "networkPlatformChart",
    platforms.map(row => platformName(row[0])),
    platforms.map(row => row[1]),
    tr("Kapcsolatok", "Edges"),
    platforms.map(row => platformColor(row[0]))
  );

  const componentDistribution = {};

  (network.component_sizes || [])
    .forEach(size => {

      componentDistribution[size] =
        (componentDistribution[size] || 0) + 1;

    });

  const components = entries(componentDistribution)
    .sort((a, b) => Number(a[0]) - Number(b[0]));

  barChart(
    "componentChart",
    components.map(row =>
      `${row[0]} ${tr("szereplő", "nodes")}`
    ),
    components.map(row => row[1]),
    tr("Kapcsolati csoportok", "Components"),
    COLORS.purple
  );

  renderExtendedNetworkTable(data);

  renderTable(
    "priorityTable",
    [
      "#",
      tr("Platformok", "Platforms"),
      tr("Azonos szövegek", "Exact texts"),
      tr("Közös URL-ek", "Shared URLs"),
      tr("Medián késés", "Median lag"),
      tr("Időmegfigyelések", "Timing observations"),
      tr("Vezető szerep aránya", "Leading share"),
      tr("Prioritási pontszám", "Priority score")
    ],
    (priority.top_patterns || [])
      .map((pattern, i) => [
        i + 1,
        (pattern.platforms || []).map(platformName).join(", "),
        num(pattern.distinct_exact_texts),
        num(pattern.distinct_shared_urls),
        lagText(pattern.median_lag_seconds),
        num(pattern.timing_observations),
        validNumber(pattern.leading_share)
          ? pct(pattern.leading_share * 100, 1)
          : "—",
        num(pattern.priority_score)
      ])
  );
}

function renderExtendedNetworkTable(data) {

  const selected =
    $("networkPlatformFilter")?.value || "all";

  const patterns =
    data.extended_network.top_patterns || [];

  const filtered = patterns
    .map((pattern, i) => ({
      pattern,
      rank: i + 1
    }))
    .filter(({ pattern }) =>

      selected === "all" ||
      (pattern.platforms || []).some(platform =>
        String(platform).toLowerCase() === selected
      )

    );

  renderTable(
    "extendedNetworkTable",
    [
      "#",
      tr("Platformok", "Platforms"),
      tr("Azonos szövegek", "Exact texts"),
      tr("Hasonló párok", "Similar pairs"),
      tr("Közös URL-ek", "Shared URLs"),
      tr("Aktív napok", "Active days"),
      tr("Medián késés", "Median lag"),
      tr("Platformközi", "Cross-platform")
    ],
    filtered.map(({ pattern, rank }) => [
      rank,
      (pattern.platforms || []).map(platformName).join(", "),
      num(pattern.exact_texts),
      num(pattern.similar_text_pairs),
      num(pattern.shared_urls),
      num(pattern.active_days),
      lagText(pattern.median_lag_seconds),
      yesNo(pattern.cross_platform)
    ])
  );
}

/* =====================================================
   05 - BEHAVIOR ANALYSIS
   ===================================================== */

function renderBehavior(data) {

  const behavior = data.behavior_analysis;

  const platforms = sortedEntries(
    behavior.platforms
  );

  const observed = sum(
    platforms.map(row => row[1].observed_authors)
  );

  const eligible = sum(
    platforms.map(row => row[1].eligible_authors)
  );

  const regular = sum(
    platforms.map(row => row[1].regular_interval_patterns)
  );

  const volume = sum(
    platforms.map(row => row[1].high_volume_patterns)
  );

  const bursts = sum(
    platforms.map(row => row[1].burst_patterns)
  );

  renderKpis("behaviorKpis", [

    {
      label: tr("Megfigyelt szerzők", "Observed authors"),
      value: num(observed)
    },

    {
      label: tr("Vizsgálható szerzők", "Eligible authors"),
      value: num(eligible)
    },

    {
      label: tr("Vizsgálati lefedettség", "Analysis coverage"),
      value: pct(ratio(eligible, observed)),
      accent: "blue"
    },

    {
      label: tr("Szabályos időközök", "Regular intervals"),
      value: num(regular),
      accent: "purple"
    },

    {
      label: tr("Magas aktivitás", "High volume"),
      value: num(volume),
      accent: "orange"
    },

    {
      label: tr("Aktivitási kiugrások", "Burst patterns"),
      value: num(bursts),
      accent: "orange"
    }

  ]);

  createChart(
    "behaviorChart",
    "bar",
    platforms.map(row => platformName(row[0])),
    [
      chartDataset(
        tr("Szabályos időközök", "Regular intervals"),
        platforms.map(row => row[1].regular_interval_patterns),
        COLORS.purple
      ),

      chartDataset(
        tr("Magas aktivitás", "High volume"),
        platforms.map(row => row[1].high_volume_patterns),
        COLORS.orange
      ),

      chartDataset(
        tr("Aktivitási kiugrások", "Burst patterns"),
        platforms.map(row => row[1].burst_patterns),
        COLORS.blue
      )
    ]
  );

  const hours = Array.from(
    { length: 24 },
    (_, i) => i
  );

  const hourly = behavior.hourly_activity_utc || {};

  createChart(
    "hourlyChart",
    "line",
    hours.map(hour =>
      String(hour).padStart(2, "0") + ":00"
    ),
    entries(hourly).map(([platform, values]) =>

      chartDataset(
        platformName(platform),
        hours.map(hour => values[String(hour)] ?? 0),
        platformColor(platform),
        {
          borderWidth: 2,
          tension: .2,
          pointRadius: 2,
          fill: false
        }
      )

    )
  );

  renderTable(
    "behaviorTable",
    [
      tr("Platform", "Platform"),
      tr("Megfigyelt szerzők", "Observed authors"),
      tr("Vizsgálható szerzők", "Eligible authors"),
      tr("Szabályos időközök", "Regular intervals"),
      tr("Magas aktivitás", "High volume"),
      tr("Aktivitási kiugrások", "Burst patterns")
    ],
    platforms.map(([platform, stats]) => [
      platformName(platform),
      num(stats.observed_authors),
      num(stats.eligible_authors),
      num(stats.regular_interval_patterns),
      num(stats.high_volume_patterns),
      num(stats.burst_patterns)
    ])
  );

  const parameterNames = {

    minimum_observed_posts: tr(
      "Minimum megfigyelt bejegyzés",
      "Minimum observed posts"
    ),

    regularity_cv_threshold: tr(
      "Időközök relatív szórásának küszöbe (CV)",
      "Interval coefficient of variation threshold"
    ),

    high_volume_daily_threshold: tr(
      "Magas napi aktivitás küszöbe",
      "High daily volume threshold"
    ),

    burst_minutes: tr(
      "Aktivitási időablak (perc)",
      "Burst window (minutes)"
    ),

    burst_post_threshold: tr(
      "Aktivitási kiugrás minimuma",
      "Burst post threshold"
    )

  };

  renderTable(
    "behaviorThresholdTable",
    [
      tr("Paraméter", "Parameter"),
      tr("Érték", "Value")
    ],
    entries(behavior.parameters).map(([key, value]) => [
      parameterNames[key] || key,
      num(value, 3)
    ])
  );
}

/* =====================================================
   06 - MIGRATION TOPICS
   ===================================================== */

function renderTopics(data) {

  const topics = data.narrative_analysis;

  const ranked = rankedEntries(
    topics.topic_counts
  );

  const coverage = ratio(
    topics.categorized_posts,
    topics.analyzed_posts
  );

  renderKpis("topicKpis", [

    {
      label: tr("Elemzett bejegyzések", "Analyzed posts"),
      value: num(topics.analyzed_posts)
    },

    {
      label: tr("Besorolt bejegyzések", "Categorized posts"),
      value: num(topics.categorized_posts),
      accent: "blue"
    },

    {
      label: tr("Besorolatlan bejegyzések", "Uncategorized posts"),
      value: num(topics.uncategorized_posts)
    },

    {
      label: tr("Tematikus lefedettség", "Classification coverage"),
      value: pct(coverage),
      accent: "purple"
    }

  ]);

  barChart(
    "topicChart",
    ranked.map(row => topicName(row[0])),
    ranked.map(row => row[1]),
    tr("Bejegyzések", "Posts"),
    ranked.map((row, i) =>
      PALETTE[i % PALETTE.length]
    ),
    true
  );

  createChart(
    "coverageChart",
    "doughnut",
    [
      tr("Besorolt", "Categorized"),
      tr("Besorolatlan", "Uncategorized")
    ],
    [
      chartDataset(
        tr("Bejegyzések", "Posts"),
        [
          topics.categorized_posts,
          topics.uncategorized_posts
        ],
        [
          COLORS.blue,
          COLORS.gray
        ],
        {
          borderColor: "#ffffff",
          borderWidth: 2
        }
      )
    ],
    {
      cutout: "68%"
    }
  );

  const filter = $("topicFilter");

  if (filter) {

    const selected = filter.value;

    filter.replaceChildren();

    const all = document.createElement("option");

    all.value = "all";

    all.textContent = tr(
      "Összes téma",
      "All topics"
    );

    filter.appendChild(all);

    ranked.forEach(([key]) => {

      const option = document.createElement("option");

      option.value = key;
      option.textContent = topicName(key);

      filter.appendChild(option);

    });

    if (Array.from(filter.options)
      .some(option => option.value === selected)) {

      filter.value = selected;

    }

  }

  renderTopicTrend(data);

  const topicKeys = ranked.map(row => row[0]);

  renderTable(
    "topicPlatformTable",
    [
      tr("Platform", "Platform"),
      ...topicKeys.map(topicName)
    ],
    sortedEntries(topics.platform_topics)
      .map(([platform, counts]) => [
        platformName(platform),
        ...topicKeys.map(key => num(counts[key] || 0))
      ])
  );

  renderTable(
    "topicTable",
    [
      tr("Témakör", "Topic"),
      tr("Bejegyzések", "Posts"),
      tr("Elemzett bejegyzések aránya", "Share of analyzed posts")
    ],
    ranked.map(([key, count]) => [
      topicName(key),
      num(count),
      pct(ratio(count, topics.analyzed_posts))
    ])
  );
}

function renderTopicTrend(data) {

  const topics = data.narrative_analysis;

  const daily = sortedEntries(topics.daily_topics);

  const selected = $("topicFilter")?.value || "all";

  const keys = selected === "all"
    ? rankedEntries(topics.topic_counts).map(row => row[0])
    : [selected];

  createChart(
    "topicTrendChart",
    "line",
    daily.map(row => row[0]),
    keys.map((key, i) =>

      chartDataset(
        topicName(key),
        daily.map(row => row[1][key] || 0),
        PALETTE[i % PALETTE.length],
        {
          borderWidth: 2,
          tension: .15,
          pointRadius: 1,
          pointHoverRadius: 5,
          fill: false
        }
      )

    )
  );
}

/* =====================================================
   07 - HISTORICAL ANALYSIS
   ===================================================== */

function renderHistorical(data) {

  const history = data.historical_analysis;

  const periods = history.periods_days || {};

  const keys = ["1", "7", "30", "90"];

  const labels = keys.map(key =>
    key === "1"
      ? tr("24 óra", "24 hours")
      : `${key} ${tr("nap", "days")}`
  );

  keys.forEach(key => {

    const period = periods[key] || {};

    const element = $(`change${key}d`);

    if (!element) return;

    element.classList.remove(
      "trend-up",
      "trend-down",
      "trend-flat",
      "trend-na"
    );

    const available =
      period.comparison_available === true;

    const change = available
      ? period.rate_change_percent
      : null;

    element.textContent = signedPct(change);

    element.classList.add(

      !validNumber(change)
        ? "trend-na"
        : change > 0
          ? "trend-up"
          : change < 0
            ? "trend-down"
            : "trend-flat"

    );

    const detail = available

      ? tr(
        `${num(period.current_signals)} jelzés, ` +
        `korábban ${num(period.previous_signals)}`,

        `${num(period.current_signals)} signals, ` +
        `previously ${num(period.previous_signals)}`
      )

      : tr(
        `${num(period.current_signals)} jelzés. ` +
        "Nincs teljes összehasonlítási időszak.",

        `${num(period.current_signals)} signals. ` +
        "Incomplete comparison period."
      );

    setText(`detail${key}d`, detail);

  });

  createChart(
    "historicalRateChart",
    "bar",
    labels,
    [

      chartDataset(
        tr("Aktuális időszak", "Current period"),
        keys.map(key =>
          periods[key]?.current_signals_per_1000_posts ?? null
        ),
        COLORS.blue
      ),

      chartDataset(
        tr("Előző időszak", "Previous period"),
        keys.map(key =>
          periods[key]?.comparison_available
            ? periods[key].previous_signals_per_1000_posts
            : null
        ),
        COLORS.gray
      )

    ]
  );

  createChart(
    "historicalPatternChart",
    "bar",
    labels,
    [

      chartDataset(
        tr("Új minták", "New patterns"),
        keys.map(key =>
          periods[key]?.comparison_available
            ? periods[key].new_in_current_period
            : null
        ),
        COLORS.blue
      ),

      chartDataset(
        tr("Visszatérő minták", "Recurring patterns"),
        keys.map(key =>
          periods[key]?.comparison_available
            ? periods[key].recurring_patterns
            : null
        ),
        COLORS.purple
      )

    ]
  );

  renderTable(
    "historicalTable",
    [
      tr("Időszak", "Period"),
      tr("Aktuális bejegyzések", "Current posts"),
      tr("Előző bejegyzések", "Previous posts"),
      tr("Aktuális jelzések", "Current signals"),
      tr("Előző jelzések", "Previous signals"),
      tr("Aktuális / 1000", "Current / 1,000"),
      tr("Előző / 1000", "Previous / 1,000"),
      tr("Változás", "Change"),
      tr("Összehasonlítható", "Comparable")
    ],
    keys.map((key, i) => {

      const p = periods[key] || {};

      return [
        labels[i],
        num(p.current_posts),
        num(p.previous_posts),
        num(p.current_signals),
        num(p.previous_signals),
        num(p.current_signals_per_1000_posts, 3),
        p.comparison_available
          ? num(p.previous_signals_per_1000_posts, 3)
          : "—",
        p.comparison_available
          ? signedPct(p.rate_change_percent)
          : "—",
        yesNo(p.comparison_available)
      ];

    })
  );

  renderTable(
    "historicalPatternTable",
    [
      tr("Időszak", "Period"),
      tr("Új minták", "New patterns"),
      tr("Visszatérő minták", "Recurring patterns"),
      tr("Erősödő minták", "Strengthening patterns"),
      tr("Gyengülő minták", "Weakening patterns")
    ],
    keys.map((key, i) => {

      const p = periods[key] || {};

      const fields = [
        "new_in_current_period",
        "recurring_patterns",
        "strengthening_patterns",
        "weakening_patterns"
      ];

      return [
        labels[i],
        ...fields.map(field =>
          p.comparison_available
            ? num(p[field])
            : "—"
        )
      ];

    })
  );
}

/* =====================================================
   08 - DATA QUALITY
   ===================================================== */

function renderQuality(data) {

  const urls = data.url_coordination;

  const validation = urls.url_validation || {};

  const history = data.historical_analysis;

  const coverage = ratio(
    data.analyzed_posts,
    data.total_posts
  );

  renderKpis("qualityKpis", [

    {
      label: tr("Feldolgozási arány", "Processing coverage"),
      value: pct(coverage),
      accent: "blue"
    },

    {
      label: tr("Kizárt bejegyzések", "Excluded posts"),
      value: num(data.total_posts - data.analyzed_posts)
    },

    {
      label: tr("Elfogadott URL-előfordulások", "Accepted URL occurrences"),
      value: num(validation.accepted_url_occurrences)
    },

    {
      label: tr("Elutasított URL-előfordulások", "Rejected URL occurrences"),
      value: num(validation.rejected_url_occurrences),
      accent: "orange"
    }

  ]);

  createChart(
    "urlValidationChart",
    "doughnut",
    [
      tr("Elfogadott", "Accepted"),
      tr("Elutasított", "Rejected")
    ],
    [
      chartDataset(
        tr("URL-előfordulások", "URL occurrences"),
        [
          validation.accepted_url_occurrences ?? null,
          validation.rejected_url_occurrences ?? null
        ],
        [
          COLORS.blue,
          COLORS.orange
        ],
        {
          borderColor: "#ffffff",
          borderWidth: 2
        }
      )
    ],
    {
      cutout: "68%"
    }
  );

  renderTable(
    "qualityTable",
    [
      tr("Mutató", "Indicator"),
      tr("Érték", "Value")
    ],
    [

      [
        tr("Elemzőmotor verziója", "Analysis engine version"),
        data.analysis_version
      ],

      [
        tr("JSON-séma verziója", "JSON schema version"),
        data.schema_version
      ],

      [
        tr("Elemzés elkészítése", "Analysis generated at"),
        formatDate(data.generated_at)
      ],

      [
        tr("Adatok referenciaideje", "Data reference time"),
        formatDate(data.reference_at)
      ],

      [
        tr("Legrégebbi megfigyelt bejegyzés", "Earliest observed post"),
        formatDate(history.earliest_observed_post)
      ],

      [
        tr("Feldolgozási arány", "Processing coverage"),
        pct(coverage)
      ],

      [
        tr("Nyers URL-előfordulások", "Raw URL occurrences"),
        num(validation.raw_url_occurrences)
      ],

      [
        tr("URL-elutasítási arány", "URL rejection rate"),
        pct(validation.rejection_rate_percent)
      ],

      [
        tr("Saját URL-ek kizárása", "Own URL exclusions"),
        num(validation.own_url_exclusions)
      ],

      ...entries(data.excluded_posts).map(([key, value]) => [
        `${tr("Kizárás", "Exclusion")}: ${key}`,
        num(value)
      ])

    ]
  );

  renderMethodology(data);
}

/* =====================================================
   METHODOLOGY AND LIMITATIONS
   ===================================================== */

function renderTextList(id, items) {

  const container = $(id);

  if (!container) return;

  container.replaceChildren();

  const list = document.createElement("ul");

  items.filter(Boolean).forEach(item => {

    const li = document.createElement("li");

    li.textContent = String(item);

    list.appendChild(li);

  });

  container.appendChild(list);
}

function renderMethodology(data) {

  const modules = [

    data,
    data.recurring_coordination,
    data.similar_text_coordination,
    data.url_coordination,
    data.temporal_activity,
    data.priority_network,
    data.extended_network,
    data.behavior_analysis,
    data.narrative_analysis,
    data.historical_analysis

  ].filter(Boolean);

  const methods = [];

  const limitations = [];

  modules.forEach(module => {

    if (module.method) {
      methods.push(module.method);
    }

    if (module.score_method) {
      methods.push(module.score_method);
    }

    if (Array.isArray(module.limitations)) {

      limitations.push(...module.limitations);

    }

  });

  if (language === "hu") {

    renderTextList("methodologyContent", [

      "Azonos szövegek felismerése különböző szerzők " +
      "normalizált bejegyzései alapján.",

      "A hasonló szövegek felismerése karakteralapú " +
      "trigramok Jaccard-hasonlóságával.",

      "Közös beágyazott URL-ek és ismétlődő " +
      "szerzőpárok vizsgálata.",

      "Kibővített hálózatelemzés több különböző " +
      "napon megfigyelt ismétlődő tartalmak alapján.",

      "Publikálási időközök, magas napi aktivitás " +
      "és rövid időablakban jelentkező kiugrások vizsgálata.",

      "Többnyelvű, kulcsszóalapú, többcímkés " +
      "tematikus besorolás.",

      "Azonos hosszúságú történeti időszakok " +
      "összehasonlítása, bejegyzésszámra normalizálva.",

      "Az elemzőmotor eredeti angol módszertani leírásai:",

      ...new Set(methods)

    ]);

    renderTextList("limitationsContent", [

      "A koordináció nem bizonyít bottevékenységet " +
      "vagy közös irányítást.",

      "A megfigyelt adatok nem reprezentálják " +
      "szükségszerűen a teljes platformot.",

      "A közös hírforrások és a legitim időzített " +
      "publikálás hasonló mintákat eredményezhetnek.",

      "A hálózat nem azonosítja ugyanazt a személyt " +
      "különböző platformokon.",

      "A tematikus besorolás nem teljes körű, " +
      "és nem alkalmas önmagában szándék megállapítására.",

      "A megfigyelt dátumtartomány nem bizonyítja " +
      "az adatgyűjtés folyamatosságát.",

      "A napi diagramok az exportált dátumokat mutatják. " +
      "A hiányzó napok nem feltétlenül jelentenek nulla aktivitást.",

      "Az elemzőmotor eredeti angol korlátozásai:",

      ...new Set(limitations)

    ]);

  } else {

    renderTextList(
      "methodologyContent",
      [...new Set(methods)]
    );

    renderTextList(
      "limitationsContent",
      [
        ...new Set(limitations),

        "Missing dates in daily charts do not " +
        "necessarily indicate zero activity."
      ]
    );

  }
}

/* =====================================================
   MAIN DASHBOARD RENDERING
   ===================================================== */

function renderDashboard() {

  if (!DATA) return;

  renderOverview(DATA);
  renderPlatforms(DATA);
  renderCoordination(DATA);
  renderNetwork(DATA);
  renderBehavior(DATA);
  renderTopics(DATA);
  renderHistorical(DATA);
  renderQuality(DATA);

  setText(
    "footerVersion",
    `Dashboard V16.2 | Analysis V${DATA.analysis_version}`
  );

  if (typeof Chart === "undefined") {

    const box = $("errorBox");

    if (box) {

      box.hidden = false;

      box.textContent = tr(
        "A diagramkönyvtár nem érhető el. " +
        "A táblázatok és a mutatók továbbra is használhatók.",

        "The chart library is unavailable. " +
        "Tables and indicators remain available."
      );

    }

  }
}

/* =====================================================
   INTERNAL NAVIGATION
   ===================================================== */

function initializeNavigation() {

  const links = Array.from(
    document.querySelectorAll(".section-nav a")
  );

  links.forEach(link => {

    link.addEventListener("click", () => {

      links.forEach(item =>
        item.classList.remove("active")
      );

      link.classList.add("active");

    });

  });

  if (!("IntersectionObserver" in window)) return;

  const observer = new IntersectionObserver(

    records => {

      records.forEach(record => {

        if (!record.isIntersecting) return;

        links.forEach(link => {

          link.classList.toggle(
            "active",
            link.getAttribute("href") ===
              `#${record.target.id}`
          );

        });

      });

    },

    {
      rootMargin: "-15% 0px -65% 0px",
      threshold: 0
    }

  );

  document.querySelectorAll(".dashboard-section")
    .forEach(section => observer.observe(section));
}

/* =====================================================
   INITIALIZATION
   ===================================================== */

function initialize() {

  initializeLanguage();

  $("langHu")?.addEventListener(
    "click",
    () => changeLanguage("hu")
  );

  $("langEn")?.addEventListener(
    "click",
    () => changeLanguage("en")
  );

  $("refreshButton")?.addEventListener(
    "click",
    loadData
  );

  $("networkPlatformFilter")?.addEventListener(
    "change",
    () => {

      if (DATA) renderExtendedNetworkTable(DATA);

    }
  );

  $("topicFilter")?.addEventListener(
    "change",
    () => {

      if (DATA) renderTopicTrend(DATA);

    }
  );

  for (const id of ["regionalFrom", "regionalTo", "regionalPlatform"]) $(id)?.addEventListener("change", renderRegional);
  $("regionalEnglishTrend")?.addEventListener("change", renderRegional);
  $("regionalReset")?.addEventListener("click", () => { for(const id of ["regionalFrom","regionalTo"]) if($(id)) $(id).value=""; if($("regionalPlatform")) $("regionalPlatform").value="all"; renderRegional(); });
  initializeNavigation();

  loadData();

  window.setInterval(() => {

    if (!document.hidden) loadData();

  }, CONFIG.refreshInterval);

  document.addEventListener(
    "visibilitychange",
    () => {

      if (!document.hidden) loadData();

    }
  );

}

/* V16.2: independent regional intelligence module */
let REGIONAL = null, regionalLoading = false, regionalError = null;
const regionalCharts = ['regionalLanguageChart','regionalLanguageTrend','regionalRegionChart','regionalCountryChart','regionalTopicChart','regionalTopicTrend'];
function regionalName(kind,k) {
  if (['UNKNOWN','unknown','uncategorized','GLOBAL'].includes(k)) return ({UNKNOWN:tr('Ismeretlen','Unknown'),unknown:tr('Ismeretlen','Unknown'),uncategorized:tr('Besorolatlan','Uncategorized'),GLOBAL:tr('Globális','Global')})[k];
  const m=REGIONAL?.[kind+'_metadata']?.[k];
  if(m) return m['label_'+language] || m.name || k;
  try { if(kind==='language'||kind==='country') return new Intl.DisplayNames([locale()],{type:kind==='country'?'region':'language'}).of(k); } catch(e) {}
  return k;
}
function regionalMatrix(id, matrix, kind, rowName) {
  const f=id==="regionalLanguagePlatform" && !($("regionalFrom")?.value||$("regionalTo")?.value||($("regionalPlatform")?.value||"all")!=="all") && !Object.keys(matrix).some(k=>k.toLowerCase()==="facebook") ? FACEBOOK_SAMPLE : null;
  const keys=[...new Set([...Object.values(matrix).flatMap(Object.keys),...(f?FB_LANGUAGES:[])])].sort((a,b)=>Object.values(matrix).reduce((s,v)=>s+(v[b]||0)-(v[a]||0),0));
  const rows=sortedEntries(matrix).map(([k,v])=>[rowName(k),...keys.map(c=>num(v[c]||0))]);
  if(f) rows.push([facebookSampleLabel(),...keys.map(c=>FB_LANGUAGES.includes(c)?num(f.languages[c]):"—")]);
  renderTable(id,[tr('Csoport','Group'),...keys.map(k=>regionalName(kind,k))],rows);
  if(id==="regionalLanguagePlatform") setText("facebookLanguageNote",f?facebookSampleNote()+tr(" A Facebook nyelvei kizárólag a migrációs találatok becslései."," Facebook languages are estimates among migration matches only."):tr("A Facebook-minta eltérő módszertanú; dátum- és platformfilterrel nem kapcsolható ehhez a táblázathoz."," Facebook uses a different sampling method; not joined to this table under date or platform filters."));
}
const regionalExcluded = k => ['unknown','uncategorized'].includes(k.toLowerCase());
function regionalNote(id,counts,kind){
  const canvas=$(id); if(!canvas)return;
  const panel=canvas.closest('.panel'); if(!panel)return;
  let note=$(id+'Note'); if(!note){note=document.createElement('div');note.id=id+'Note';note.className='regional-chart-note';panel.insertBefore(note,panel.querySelector('.chart-container'));}
  const n=entries(counts).filter(([k])=>regionalExcluded(k)).reduce((s,[k,v])=>s+v,0);
  note.textContent=(kind==='topic'?tr('Besorolatlan','Uncategorized'):tr('Ismeretlen','Unknown'))+': '+num(n);
  if(kind==='language')note.textContent+=' · '+tr('Angol','English')+': '+num(counts.en||0);
}
function regionalRank(id,counts,kind) {
  regionalNote(id,counts,kind);
  const rows=rankedEntries(counts).filter(([k])=>!regionalExcluded(k)&&!(kind==='language'&&k==='en')).slice(0,15);
  barChart(id,rows.map(([k])=>regionalName(kind,k)),rows.map(r=>r[1]),tr('Bejegyzések','Posts'),rows.map((_,i)=>PALETTE[i%PALETTE.length]),true);
}
function regionalTrend(id,daily,counts,kind) {
  regionalNote(id,counts,kind);
  const rows=sortedEntries(daily), keys=rankedEntries(counts).filter(([k])=>!regionalExcluded(k)&&!(kind==='language'&&k==='en'&&!$('regionalEnglishTrend')?.checked)).slice(0,6).map(r=>r[0]);
  createChart(id,'line',rows.map(r=>r[0]),keys.map((k,i)=>chartDataset(regionalName(kind,k),rows.map(r=>r[1][k]||0),PALETTE[i],{pointRadius:0,borderWidth:2,fill:false})));
}
let regionalLeaflet=null;
function regionalMap(counts) {
 const el=$('regionalMap');if(!el)return;
 if(regionalLeaflet){regionalLeaflet.remove();regionalLeaflet=null;} el.replaceChildren();
 if(!window.L){el.textContent=tr('A térképkönyvtár nem érhető el.','Map library unavailable.');return;}
 const rows=rankedEntries(counts).map(([k,n])=>({m:REGIONAL.location_metadata[k],n})).filter(({m,n})=>m&&validNumber(m.latitude)&&validNumber(m.longitude)&&n>0);
 if(!rows.length){el.textContent=tr('Nincs helyszínadat.','No location data.');return;}
 const map=regionalLeaflet=L.map(el,{preferCanvas:true}).setView([35,15],3);
 L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'}).addTo(map);
 const color=n=>n>=100?'#d94a45':n>=20?'#e78a00':'#1199d3';
 const total=rows.reduce((s,r)=>s+r.n,0);
 for(const {m,n} of rows){const popup=document.createElement('div');popup.textContent=`${m.name} (${m.country||''}): ${num(n)} ${tr('említés','mentions')} · ${pct(ratio(n,total))}`;L.circleMarker([m.latitude,m.longitude],{radius:Math.min(25,4+Math.sqrt(n)/2),color:'#073a58',weight:1.5,fillColor:color(n),fillOpacity:.8}).bindPopup(popup).addTo(map);}
 const legend=L.control({position:'bottomleft'});legend.onAdd=()=>{const x=L.DomUtil.create('div','v162-map-legend');x.textContent=tr('Említések: kék 1–19 · narancs 20–99 · piros 100+','Mentions: blue 1–19 · orange 20–99 · red 100+');return x;};legend.addTo(map);
 requestAnimationFrame(()=>{if(regionalLeaflet!==map)return;map.invalidateSize();map.fitBounds(rows.map(({m})=>[m.latitude,m.longitude]),{padding:[35,35],maxZoom:6});});
}
function renderRegional(){
  setText('regionalStatus',regionalLoading?tr('Betöltés…','Loading…'):regionalError?tr('Betöltési hiba','Loading error'):REGIONAL?formatDate(REGIONAL.generated_at):tr('Adatokra vár','Awaiting data'));
  const err=$('regionalError');if(err){err.hidden=!regionalError;err.textContent=regionalError||'';}
  if(!REGIONAL)return;
  const d=REGIONAL,q=d.quality,from=$('regionalFrom')?.value||'',to=$('regionalTo')?.value||'',p=$('regionalPlatform')?.value||'all';
  const filtered=!!(from||to||p!=='all');
  const combined=p!=='all'&&(from||to); const dateOnly=p==='all'&&(from||to);
  const add=(o,k,n)=>o[k]=(o[k]||0)+n;
  const merge=(rows)=>{const o={};for(const v of Object.values(rows))for(const [k,n] of entries(v))add(o,k,n);return o;};
  const inDate=k=>(!from||k>=from)&&(!to||k<=to);
  const daily=k=>Object.fromEntries(entries(d[k]).filter(([day])=>inDate(day)));
  let langs=d.language_counts,regions=d.region_counts,topics=d.topic_counts,countries=d.country_counts,locations=d.location_counts,lp=d.platform_language,pt=d.platform_topic,rt=d.region_topic,dl=d.daily_language,dt=d.daily_topic,il=d.influence_language,ir=d.influence_region,it=d.influence_topic,total=q.analyzed_posts,flag=q.influence_flagged_posts;
  if(filtered){langs={};regions={};topics={};lp={};pt={};rt={};dl={};dt={};il={};ir={};it={};total=0;flag=0;
    for(const c of d.filter_cells){if(!inDate(c.date)||(p!=='all'&&c.platform!==p))continue;const n=c.count;total+=n;add(langs,c.language,n);add(lp[c.platform]??={},c.language,n);add(dl[c.date]??={},c.language,n);for(const r of c.regions){add(regions,r,n);for(const t of c.topics)add(rt[r]??={},t,n);}for(const t of c.topics){add(topics,t,n);add(pt[c.platform]??={},t,n);add(dt[c.date]??={},t,n);}if(c.influence_flag){flag+=n;add(il,c.language,n);c.regions.forEach(r=>add(ir,r,n));c.topics.forEach(t=>add(it,t,n));}}
    countries=combined?null:dateOnly?merge(daily('daily_country')):d.platform_country[p]||{};
    locations=combined?null:dateOnly?merge(daily('daily_location')):d.platform_location[p]||{};
  }
  setText('regionalFilterNote',tr('A szűrés csak a regionális modulra vonatkozik. ','Filters apply only to the regional module. ')+(filtered?tr(`Részleges szűrt minta: ${num(total)} bejegyzés. A teljes exportból ${num(d.filter_cells_omitted_posts)} bejegyzés hiányzik. Az ország- és helyszínadatok külön összesítésből származnak; kombinált szűrésnél nem elérhetők.`,`Partial filtered sample: ${num(total)} posts. ${num(d.filter_cells_omitted_posts)} posts omitted from the filter export. Country and location data use separate aggregates and are unavailable for combined filters.`):tr(`Teljes összesítés, kezdődátum: ${d.start_date}.`,`Full aggregates, start date: ${d.start_date}.`)));
  renderKpis('regionalKpis',[{label:tr('Elemzett bejegyzések','Analyzed posts'),value:num(total)},{label:tr('Nyelvi lefedettség','Language coverage'),value:pct(ratio(total-(langs.unknown||0),total))},{label:tr('Befolyásolási jelzéssel','Influence flagged'),value:num(flag)}]);
  regionalRank('regionalLanguageChart',langs,'language');regionalTrend('regionalLanguageTrend',dl,langs,'language');regionalRank('regionalRegionChart',regions,'region');regionalRank('regionalTopicChart',topics,'topic');regionalTrend('regionalTopicTrend',dt,topics,'topic');
  regionalRank('regionalCountryChart',countries||{},'country');regionalMap(locations||{});
  const headers=[tr('Kategória','Category'),tr('Bejegyzések','Posts'),tr('Arány','Share')];
  for(const [id,counts,kind] of [['regionalLanguageTable',langs,'language'],['regionalRegionTable',regions,'region']])renderTable(id,headers,rankedEntries(counts).map(([k,n])=>[regionalName(kind,k),num(n),pct(ratio(n,total))]));
  renderTable('regionalLocationTable',[tr('Helyszín','Location'),tr('Említések','Mentions')],rankedEntries(locations||{}).map(([k,n])=>[regionalName('location',k),num(n)]));
  regionalMatrix('regionalLanguagePlatform',lp,'language',platformName);regionalMatrix('regionalPlatformTopic',pt,'topic',platformName);regionalMatrix('regionalRegionTopic',rt,'topic',k=>regionalName('region',k));
  renderTable('regionalInfluenceTable',[tr('Dimenzió','Dimension'),tr('Kategória','Category'),tr('Jelzett bejegyzések','Flagged posts')],[['language',il],['region',ir],['topic',it]].flatMap(([kind,o])=>rankedEntries(o).map(([k,n])=>[kind,regionalName(kind,k),num(n)])));
  renderTable('regionalQualityTable',[tr('Mutató','Indicator'),tr('Érték','Value')],[[tr('Teljes adatbázis','Full database'),num(q.database_posts)],[tr('Teljes elemzett minta','Full analyzed sample'),num(q.analyzed_posts)],[tr('Nyelvi lefedettség (teljes)','Language coverage (full)'),pct(q.language_coverage_percent)],[tr('Régiós lefedettség (teljes)','Region coverage (full)'),pct(q.region_coverage_percent)],[tr('Tematikus lefedettség (teljes)','Topic coverage (full)'),pct(q.topic_coverage_percent)],[tr('Szűrésből kimaradt','Omitted from filter export'),num(d.filter_cells_omitted_posts)],[tr('Szabályverzió','Rules version'),d.rules_version]]);
}
async function loadRegional(){if(regionalLoading)return;regionalLoading=true;regionalError=null;const controller=new AbortController();const timer=setTimeout(()=>controller.abort(),30000);try{const u=new URL('./regional-intelligence.json',window.location.href);u.searchParams.set('t',Date.now());const r=await fetch(u,{cache:'no-store',signal:controller.signal});if(!r.ok)throw Error('HTTP '+r.status);const d=await r.json();if(!d.quality||!Array.isArray(d.filter_cells)||!d.location_metadata||!d.language_counts||!d.region_counts||!d.topic_counts)throw Error('Invalid regional schema');REGIONAL=d;}catch(e){regionalError=e.message;}finally{clearTimeout(timer);regionalLoading=false;renderRegional();}}

if (document.readyState === "loading") {

  document.addEventListener(
    "DOMContentLoaded",
    initialize
  );

} else {

  initialize();

}

/* V18.7.2 — isolated narrative dashboard */
(() => {
'use strict';
const $=id=>document.getElementById('narrative'+id), hu=()=>document.documentElement.lang!=='en', t=(h,e)=>hu()?h:e;
const fields=['Platform','Language','Topic','Region'], colors=['#1199d3','#7957d5','#e78a00','#21a96b','#d94a45','#64748b'];
let data=null,page=0,selected=null,busy=false; const charts={};
const counts=(r,k)=>r.label.counts[k]||{};
const topicNames={migration_routes:['Migrációs útvonalak','Migration routes'],migration_policy:['Migrációs politika','Migration policy'],human_smuggling:['Embercsempészet','Human smuggling'],human_trafficking:['Emberkereskedelem','Human trafficking'],border_security:['Határbiztonság','Border security'],humanitarian_situation:['Humanitárius helyzet','Humanitarian situation'],security_related:['Biztonsági kérdések','Security issues'],pro_migration_messaging:['Migrációt támogató üzenetek','Pro-migration messaging'],anti_migration_messaging:['Migrációellenes üzenetek','Anti-migration messaging'],verification_related:['Információellenőrzés','Information verification'],uncategorized:['Besorolatlan','Uncategorized']};
const names={migration_routes:'Migrációs útvonalak',migration_policy:'Migrációs politika',human_smuggling:'Embercsempészet',human_trafficking:'Emberkereskedelem',border_security:'Határbiztonság',humanitarian_situation:'Humanitárius helyzet',uncategorized:'Besorolatlan',UNKNOWN:'Ismeretlen',unknown:'Ismeretlen',MIDDLE_EAST:'Közel-Kelet',WESTERN_MED:'Nyugat-Mediterráneum',NORTH_AFRICA:'Észak-Afrika',SOUTH_ASIA:'Dél-Ázsia',ENGLISH_CHANNEL:'La Manche',HORN_OF_AFRICA:'Afrika szarva',WEST_AFRICAN:'Nyugat-Afrika',GLOBAL:'Globális'};
const oldName=k=>topicNames[k]?topicNames[k][hu()?0:1]:({x:'X',reddit:'Reddit',telegram:'Telegram',mastodon:'Mastodon',facebook:'Facebook'}[k]||(hu()&&names[k])||String(k).replaceAll('_',' '));
const unknown=k=>['unknown','und','qme','zxx','mul',''].includes(String(k).toLowerCase());
const langName=k=>{if(unknown(k))return t('Ismeretlen','Unknown');try{return new Intl.DisplayNames([hu()?'hu':'en'],{type:'language',fallback:'none'}).of(k)||t('Ismeretlen','Unknown');}catch{return t('Ismeretlen','Unknown');}};
const name=k=>/^[a-z]{2,3}$/.test(k)&&k!=='x'?langName(k):oldName(k);
const fmt=n=>Number(n).toLocaleString(hu()?'hu-HU':'en-GB');
const duration=n=>{if(n==null)return '—';const m=Math.round(n/60);return m>=60?`${Math.floor(m/60)} ${t('óra','h')} ${m%60} ${t('perc','min')}`:n<60?`${Math.round(n)} ${t('mp','s')}`:`${m} ${t('perc','min')}`;};
const med=a=>{a=a.filter(Number.isFinite).sort((a,b)=>a-b);return a.length?(a[Math.floor((a.length-1)/2)]+a[Math.floor(a.length/2)])/2:null;};
function el(tag,txt,parent){const n=document.createElement(tag);if(txt!=null)n.textContent=txt;if(parent)parent.append(n);return n;}
function table(id,headers,rows){const root=$(id);root.replaceChildren();const tb=el('table',null,root),head=el('thead',null,tb),tr=el('tr',null,head);headers.forEach(h=>el('th',h,tr));const body=el('tbody',null,tb);rows.forEach(row=>{const tr=el('tr',null,body);row.forEach(v=>{const td=el('td',null,tr);if(v instanceof Node)td.append(v);else td.textContent=v??'—';});});}
function chart(id,entries,kind='bar',unit=''){charts[id]?.destroy();if(!window.Chart)return;charts[id]=new Chart($(id),{type:kind,data:{labels:entries.map(x=>x[0]),datasets:[{label:unit||t('Csoportok','Groups'),data:entries.map(x=>x[1]),backgroundColor:kind==='line'?colors[0]:entries.map((_,i)=>colors[i%colors.length]),borderColor:colors[0],spanGaps:false}]},options:{responsive:true,maintainAspectRatio:false,indexAxis:kind==='bar'?'y':'x',plugins:{legend:{display:false}},scales:kind==='line'?{y:{beginAtZero:true}}:{x:{beginAtZero:true}}}});}
function tally(rows,fn){const m={};for(const r of rows)for(const [k,v] of fn(r))m[k]=(m[k]||0)+v;return Object.entries(m).sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0]));}
const ranked=(rows,fn)=>tally(rows,fn).map(([k,v])=>[name(k),v]);
function options(){for(const f of fields){const s=$(f),old=s.value;const keys=new Set(data.timelines.flatMap(r=>f==='Platform'?Object.keys(counts(r,'platforms')):f==='Language'?Object.keys(counts(r,'languages')):[r.label[f.toLowerCase()]]));if(f==='Topic')Object.keys(topicNames).forEach(k=>keys.add(k));s.replaceChildren();const values=f==='Topic'?['classified','all',...Array.from(keys).filter(k=>k!=='uncategorized').sort((a,b)=>name(a).localeCompare(name(b))), 'uncategorized']:['all',...Array.from(keys).sort()];for(const k of values){const o=el('option',k==='classified'?t('Besorolt kategóriák','Classified topics'):k==='all'?t('Összes','All'):name(k),s);o.value=k;}s.value=Array.from(s.options).some(o=>o.value===old)?old:f==='Topic'?'classified':'all';}}
function showNetwork(topic,id){document.dispatchEvent(new CustomEvent('narrative:show-network',{detail:{topic,id}}));}
function openCatalogue(topic){for(const f of fields)$(f).value=f==='Topic'?topic:'all';for(const f of ['From','To','Search'])$(f).value='';selected=null;page=0;render();$('Catalogue').scrollIntoView({block:'start'});}
// Read-only operations panel: validated narrative snapshot + independent collector report.
let dailyCollector=null, dailyCollectorError=false, sourceIngestion=null, sourceIngestionError=false;
const dhCount=n=>Number.isSafeInteger(n)&&n>=0?n.toLocaleString(hu()?'hu-HU':'en-GB'):'—';
const dhDate=v=>{
  const d=new Date(v||'');
  return Number.isFinite(d.getTime())?d.toLocaleString(hu()?'hu-HU':'en-GB',{timeZone:'Europe/Budapest'})+' (Budapest)':'—';
};
const dhAge=v=>{const ms=Date.parse(v||'');return Number.isFinite(ms)?(Date.now()-ms)/3600000:Infinity;};
function renderDailyHealth(){
  const root=$('DailyMount');if(!root)return;root.replaceChildren();
  const h=data?.daily_health;
  if(h?.schema_version!==1){
    el('p',t('A részletes állapot az első új verziójú, sikeres futás után jelenik meg.','Detailed status appears after the first successful run of the new version.'),root);
    if(data?.generated_at)el('p',t('Legutóbbi rendelkezésre álló elemzés: ','Latest available analysis: ')+dhDate(data.generated_at),root);
    return;
  }
  const age=dhAge(h.completed_at), sourceAge=dhAge(h.source?.latest_collected_at);
  const stale=age>28||age<0, sourceStale=sourceAge>12||sourceAge<0;
  const headline=el('p',stale?t('FIGYELEM · az utolsó sikeresen közzétett elemzés elavult vagy időadata hibás','WARNING · the last published successful analysis is stale or has an invalid timestamp'):sourceStale?t('FIGYELEM · az elemzés friss, de a forrásadat elavult vagy időadata hiányzik','WARNING · analysis is recent but source data is stale or timestamp missing'):t('Friss, ellenőrzött elemzési pillanatkép','Recent validated analysis snapshot'),root);
  headline.className=stale?'dh-bad':sourceStale?'dh-warn':'dh-good';
  el('p',t('Feldolgozás befejezve: ','Processing completed: ')+dhDate(h.completed_at)+' · '+t('Legfrissebb tárolt begyűjtés: ','Last stored collection: ')+dhDate(h.source?.latest_collected_at),root);
  const reasons={manual:t('kézi indítás','manual'),new_archive:t('új esti archívum','new evening archive'),recovery:t('automatikus pótlás','automatic recovery')};
  el('p',t('Indítás: ','Trigger: ')+(reasons[h.reason]||'—'),root);
  const g=el('div',null,root);g.className='dh-grid';
  const cards=[
    [t('Tárolt rekordok','Stored records'),h.source?.records],
    [t('Új első észlelések az előző vízjel óta','New first-seen records since prior watermark'),h.source?.new_first_seen_since_previous_watermark],
    [t('E futásban újra/összehasonlított rekordok','Records compared/recompared this run'),h.comparison?.processed_this_run],
    [t('Új egyedi szövegvektorok','New unique text embeddings'),h.comparison?.new_embeddings],
    [t('Függő összehasonlítások az elemzőben','Pending engine comparisons'),h.comparison?.pending_after_run],
    [t('Értékelt közpolitikai állomány','Evaluated public-policy corpus'),h.classification?.with_vector],
    [t('Értékelhető, de aktuális vektor nélkül','Eligible without current vector'),h.classification?.without_current_vector],
    [t('Narratívajelölt-csoportok','Candidate narrative groups'),h.groups],
    [t('Többplatformos csoportok','Cross-platform groups'),h.cross_platform_groups],
  ];
  for(const [label,value] of cards){const k=el('div',null,g);k.className='dh-kpi';el('strong',dhCount(value),k);el('span',label,k);}
  const note=el('p',t('Az új első észlelés az előző sikeres forráspillanatkép idővízjele utáni rekordokat számolja; az első mérésnél —. Az összehasonlított rekordok új és módosult rekordokat is tartalmazhatnak. A hiányzó vektor nem igazolt feldolgozási hiba. A panel az utolsó közzétett eredményt mutatja, nem a legutolsó futási kísérlet állapotát.','New first-seen records are counted after the prior successful source watermark; — on the first measurement. Compared records may include new and changed records. A missing vector is not a confirmed processing failure. This panel shows the last published result, not the latest attempt.'),root);note.className='dh-note';
}
// Aggregates derived from the same published narrative snapshot, not a second engine.
function platformNarrativeSummary(snapshot){
  const platforms=['x','reddit','mastodon','telegram','facebook'];
  const source=snapshot?.daily_health?.source?.platform_records;
  if(!source || !Array.isArray(snapshot?.timelines))return null;
  if(platforms.some(p=>!Number.isSafeInteger(source[p])||source[p]<0))return null;
  const rows=Object.fromEntries(platforms.map(p=>[p,{platform:p,stored:source[p],members:0,groups:0,cross:0}]));
  const co=Object.fromEntries(platforms.filter(p=>p!=='facebook').map(p=>[p,0]));
  for(const g of snapshot.timelines){
    const c=g?.label?.counts?.platforms;
    if(!c||typeof c!=='object'||Array.isArray(c)||Object.values(c).some(n=>!Number.isSafeInteger(n)||n<0))return null;
    const present=Object.keys(c).filter(p=>c[p]>0);
    for(const p of platforms){
      if(!(c[p]>0))continue;
      rows[p].members+=c[p]; rows[p].groups++;
      if(present.length>1)rows[p].cross++;
    }
    if(c.facebook>0)for(const p of Object.keys(co))if(c[p]>0)co[p]++;
  }
  if(Object.values(rows).some(r=>r.members>r.stored))return null;
  return {rows,co};
}
function renderPlatformNarratives(){
  const root=$('PlatformNarrativesMount');if(!root)return;
  root.replaceChildren();
  const summary=platformNarrativeSummary(data);
  if(!summary){el('p',t('A platformonkénti narratívabontás még nem elérhető.','Platform narrative breakdown is not available yet.'),root);return;}
  const {rows,co}=summary, fb=rows.facebook;
  const labels={x:'X',reddit:'Reddit',mastodon:'Mastodon',telegram:'Telegram',facebook:'Facebook (Inoreader)'};
  const cards=el('div',null,root);cards.className='dh-grid';
  for(const [label,value] of [
    [t('Facebook-rekord az elemzett adatbázisban','Facebook records in analyzed database'),fb.stored],
    [t('Facebook-rekord narratívacsoportban','Facebook records in narrative groups'),fb.members],
    [t('Facebookot tartalmazó csoport','Groups containing Facebook'),fb.groups],
    [t('Ebből többplatformos','Cross-platform groups among these'),fb.cross],
    [t('Ebből kizárólag Facebook','Facebook-only groups'),fb.groups-fb.cross]
  ]){
    const card=el('div',null,cards);card.className='dh-kpi';el('strong',dhCount(value),card);el('span',label,card);
  }
  const action=el('button',t('Facebook-narratívák megnyitása','Open Facebook narratives'),root);action.type='button';action.className='secondary-btn';action.disabled=fb.groups===0;
  action.addEventListener('click',()=>{
    for(const f of fields)$(f).value=f==='Platform'?'facebook':'all';
    for(const f of ['From','To','Search'])$(f).value='';
    selected=null;page=0;render();$('Catalogue').scrollIntoView({block:'start'});
  });
  const graph=el('button',t('Facebook-kapcsolati háló megnyitása','Open Facebook narrative network'),root);graph.type='button';graph.className='secondary-btn';graph.style.marginInlineStart='8px';graph.disabled=fb.groups===0;
  graph.addEventListener('click',()=>document.dispatchEvent(new CustomEvent('narrative:show-network',{detail:{topic:'all',scope:fb.cross>0?'facebook_multi':'facebook_all'}})));
  const title=el('h4',t('Facebookot is tartalmazó csoportok: közös platformok','Groups containing Facebook: other platforms'),root);
  const max=Math.max(1,...Object.values(co));
  for(const [p,n] of Object.entries(co).sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0]))){
    const row=el('div',null,root);row.className='pn-bar-row';
    el('span',labels[p],row);const track=el('div',null,row);track.className='pn-bar-track';
    const bar=el('span',null,track);bar.style.width=(100*n/max)+'%';el('strong',dhCount(n),row);
  }
  const note=el('p',t('Egy csoport több másik platformot is tartalmazhat, ezért a sávok összege eltérhet a többplatformos csoportok számától. A közös csoporttagság szemantikai összefüggés, nem igazolt újraközlés.','A group may include multiple other platforms, so bars need not sum to the cross-platform group count. Shared membership is semantic similarity, not a verified repost.'),root);note.className='dh-note';
  el('h4',t('Az öt platform narratívafedettsége','Narrative coverage across five platforms'),root);
  const wrap=el('div',null,root);wrap.className='table-wrap';
  const tbl=el('table',null,wrap),head=el('thead',null,tbl),hr=el('tr',null,head);
  for(const h of [t('Platform','Platform'),t('Tárolt rekordok','Stored records'),t('Csoportba sorolt rekordok','Grouped records'),t('Csoportok','Groups'),t('Többplatformos csoportok','Cross-platform groups'),t('Csoporttagság aránya','Grouped share')])el('th',h,hr);
  const body=el('tbody',null,tbl);
  for(const r of Object.values(rows)){
    const tr=el('tr',null,body);if(r.platform==='facebook')tr.className='pn-facebook';
    for(const val of [labels[r.platform],dhCount(r.stored),dhCount(r.members),dhCount(r.groups),dhCount(r.cross)])el('td',val,tr);
    const td=el('td',null,tr), part=r.stored?r.members/r.stored:null;
    el('span',part===null?'—':(100*part).toLocaleString(hu()?'hu-HU':'en-GB',{maximumFractionDigits:1})+'%',td);
    if(part!==null){const track=el('div',null,td);track.className='pn-bar-track';const bar=el('span',null,track);bar.style.width=(100*part)+'%';}
  }
  const scope=el('p',t('Forrás: utolsó közzétett teljes narratívapillanatkép, ','Source: latest published full narrative snapshot, ')+dhDate(data.generated_at)+t('. A táblázat nem követi a lenti szűrőket. A csoporttagsági arány nem a feldolgozás sikerességének mérőszáma; a csoport nélküli rekordokat is elemezhette a rendszer.','. This table is independent of the filters below. Grouped share is not processing success; ungrouped records may also have been analyzed.'),root);scope.className='dh-note';
}
function renderDailyCollectors(){
  const root=$('CollectorMount');if(!root)return;root.replaceChildren();
  el('h4',t('Gyűjtők – legutóbbi dokumentált futás','Collectors – latest documented run'),root);
  if(!dailyCollector){const p=el('p',dailyCollectorError?t('A gyűjtőállapot nem érhető el.','Collector report unavailable.'):t('Betöltés…','Loading…'),root);p.className='dh-warn';return;}
  const stamp=dailyCollector.generated_at;
  const p=el('p',t('Gyűjtőjelentés: ','Collector report: ')+dhDate(stamp)+(dhAge(stamp)>12||dhAge(stamp)<0?t(' · elavult vagy hibás időadat',' · stale or invalid timestamp'):''),root);
  if(dhAge(stamp)>12||dhAge(stamp)<0)p.className='dh-warn';
  const report=dailyCollector;
  const wrap=el('div',null,root);wrap.className='table-wrap';
  const tbl=el('table',null,wrap),head=el('thead',null,tbl),hr=el('tr',null,head);
  for(const label of [t('Platform','Platform'),t('Legutóbbi állapot','Last status'),t('Befejezés','Completed'),t('Új rekordok a futásban','New records in run'),t('Utolsó sikeres futás*','Last successful run*'),t('Elemzett DB-példány rekordjai','Analyzed DB snapshot records')])el('th',label,hr);
  const tbody=el('tbody',null,tbl);
  const rows=[...(Array.isArray(report.history)?report.history:[]),...(Array.isArray(report.latest_run?.platforms)?report.latest_run.platforms:[])];
  const statuses={SUCCESS:t('SIKERES','SUCCESS'),PARTIAL:t('RÉSZLEGES','PARTIAL'),FAILED:t('HIBÁS','FAILED'),SKIPPED:t('KIHAGYVA','SKIPPED')};
  for(const platform of ['X','REDDIT','MASTODON','TELEGRAM']){
    const matching=rows.filter(r=>r?.platform?.toUpperCase()===platform&&Number.isFinite(Date.parse(r.completed_at||''))).sort((a,b)=>Date.parse(b.completed_at)-Date.parse(a.completed_at));
    const latest=matching[0], success=matching.find(r=>r.status==='SUCCESS');
    const tr=el('tr',null,tbody);el('td',platform==='INOREADER'?'Inoreader':platform==='FACEBOOK'?'Facebook':platform,tr);
    const status=el('td',latest?(statuses[latest.status]||t('Ismeretlen','Unknown')):platform==='FACEBOOK'?t('Külön aggregált pilot','Separate aggregate pilot'):platform==='INOREADER'?t('Nincs napi integráció','No daily integration'):t('Nincs bejegyzés','No record'),tr);
    status.className=!latest?'dh-warn':latest.status==='FAILED'?'dh-bad':latest.status==='SUCCESS'&&dhAge(latest.completed_at)<=12&&dhAge(latest.completed_at)>=0?'dh-good':'dh-warn';
    el('td',dhDate(latest?.completed_at),tr);el('td',dhCount(latest?.newly_seen_posts),tr);el('td',dhDate(success?.completed_at),tr);
    el('td',dhCount(data?.daily_health?.source?.platform_records?.[platform.toLowerCase()]),tr);
  }
  const note=el('p',t('* A gyűjtőjelentés elérhető történetében. A gyűjtőjelentés és az elemzett DB-példány eltérő időpontú lehet. Facebook és Inoreader esetén a hiány nem jelent nulla tartalmat.','* Within the available collector history. Collector report and analyzed DB snapshot may have different timestamps. Missing Facebook or Inoreader data does not mean zero content.'),root);note.className='dh-note';
}
function renderSourceIngestion(){
  const root=$('SourceIngestionMount');if(!root)return;root.replaceChildren();
  el('h4',t('Facebook és Inoreader – napi gyűjtés','Facebook and Inoreader – daily ingestion'),root);
  if(!sourceIngestion){const p=el('p',sourceIngestionError?t('A közös forrásjelentés még nem érhető el.','Unified source report unavailable.'):t('Betöltés…','Loading…'),root);p.className='dh-warn';return;}
  const d=sourceIngestion;
  el('p',t('Jelentés ideje: ','Report time: ')+dhDate(d.generated_at),root);
  const statuses={SUCCESS:t('SIKERES','SUCCESS'),FAILED:t('HIBÁS','FAILED'),NOT_CONFIGURED:t('Hitelesítés hiányzik','Authentication missing'),EMPTY_SAMPLE:t('Üres minta','Empty sample'),PARTIAL_EMPTY_SAMPLE:t('Részben üres minta','Partly empty sample'),SKIPPED_RETRY:t('Ismétlés kihagyva','Retry skipped')};
  function simpleTable(headers,rows,parent){
    const wrap=el('div',null,parent);wrap.className='table-wrap';const tbl=el('table',null,wrap),head=el('thead',null,tbl),hr=el('tr',null,head);
    headers.forEach(v=>el('th',v,hr));const body=el('tbody',null,tbl);
    rows.forEach(row=>{const tr=el('tr',null,body);row.forEach((v,i)=>{const td=el('td',v,tr);if(i===1&&headers[1]===t('Állapot','Status'))td.className=v===statuses.FAILED?'dh-bad':v===statuses.SUCCESS?'dh-good':'dh-warn';});});
  }
  simpleTable([t('Forrás','Source'),t('Állapot','Status'),t('Utolsó kísérlet','Last attempt'),t('Utolsó mentett minta','Last saved sample'),t('Mintarekordok','Sample records'),t('Mintázott / elérhető feed','Sampled / available feeds')],[
    ['Facebook (Apify)',d.providers?.facebook_apify],['Inoreader (Facebook)',d.providers?.inoreader]
  ].map(([label,p])=>{const a=p?.latest_attempt,v=p?.last_saved_sample;return [label,statuses[a?.status]||t('Nincs futási nyugta','No run receipt'),dhDate(a?.at),dhDate(v?.at),dhCount(v?.sample?.items_returned),v?.sample?.sources_tested!=null?dhCount(v.sample.sources_tested)+' / '+dhCount(v.sample.sources_available):'—'];}),root);
  const ar=d.providers?.inoreader?.last_saved_sample?.sample?.arabic_script_sample_texts;
  if(Number.isSafeInteger(ar)&&ar>=0)el('p',t('Inoreader: arab írásrendszerű mintaszövegek: ','Inoreader: Arabic-script sample texts: ')+dhCount(ar)+t(' (nem igazolt arab nyelv)',' (not verified Arabic language)'),root);
  const ip=d.providers?.inoreader, live=ip?.live_ingestion;
  if(live){
    el('h5',t('Inoreader – éles adatbázis-import','Inoreader – live database import'),root);
    simpleTable([t('Tárolt összes','Stored total'),t('Új','New'),t('Frissült','Updated'),t('Már tárolt','Already stored'),t('Lekért','Fetched'),t('Teljes / elérhető feed','Complete / available feeds')],[[dhCount(ip.stored_editorial_records),dhCount(live.inserted),dhCount(live.updated),dhCount(live.existing),dhCount(live.items_received),dhCount(live.feeds_complete)+' / '+dhCount(live.feeds_available)]],root);
    el('p',t('Import ideje: ','Import time: ')+dhDate(live.at),root);
    if(!live.coverage_complete){const w=el('p',t('Részleges lefedettség: lapozási korlát, elmaradt vagy hibás feed. A mentett tételek megmaradnak.','Partial coverage: pagination limit, deferred or failed feed. Saved records remain.'),root);w.className='dh-warn';}
    el('p',t('Kihagyott tételek (rövid, érvénytelen, zaj, operatív, elérhetőség): ','Skipped items (short, invalid, noise, operational, contact): ')+dhCount(['short','invalid','noise','operational','contact'].reduce((a,k)=>a+(Number.isInteger(live[k])?live[k]:0),0)),root);
  }
  const n=el('p',t('Az Inoreader jóváhagyott kiadói forrásainak szövege a meglévő adatbázisba kerül Facebook-forrásként; a nyilvános mintajelentés továbbra is anonim. Az Apify még összesített mintát ad. Egyik sem igazol natív újraközlést.','Inoreader editorial records enter the existing database as Facebook-source content; the public sample report remains anonymous. Apify still supplies aggregate samples. Neither verifies native reposting.'),root);n.className='dh-note';
  const details=el('details',null,root);details.className='v162-details';
  el('summary',t('Tárolt posztok és natív metaadatok lefedettsége','Stored post and native metadata coverage'),details);
  simpleTable([t('Platform','Platform'),t('Rekord','Records'),t('Azonosító','ID'),t('Szöveg','Text'),t('Linkmező','Link field'),t('Közzétételi idő','Publication time'),t('Begyűjtési idő','Collection time'),t('Nyelvmező','Language field')],(d.stored_field_coverage||[]).map(r=>[r.platform,...['records','source_id_present','text_present','http_link_present','publication_time_present','collection_time_present','language_present'].map(k=>dhCount(r[k]))]),details);
  const native=d.native_share_latest_run||[];
  simpleTable([t('Platform','Platform'),t('Megfigyelés','Observations'),t('Natív repost','Native repost'),t('Idézet','Quote'),t('Válasz','Reply'),t('Ismeretlen típus','Unknown type'),t('Forward mező ismert','Forward field known'),t('Forward pozitív','Positive forwards')],native.map(r=>[r.platform,dhCount(r.observations),r.platform==='X'?dhCount(r.native_repost):'—',r.platform==='X'?dhCount(r.native_quote):'—',r.platform==='X'?dhCount(r.native_reply):'—',r.platform==='X'?dhCount(r.native_type_unknown):'—',r.platform==='TELEGRAM'?dhCount(r.forwards_known):'—',r.platform==='TELEGRAM'?dhCount(r.forwards_positive):'—']),details);
  const meta=el('p',t('A natív összesítés platformonként a legutolsó tárolt monitorfutás megfigyeléseit mutatja. Nem egyedi életút, nem igazolt megosztási lánc. A mező megléte nem bizonyítja annak pontosságát.','Native aggregates describe observations from the last stored monitor run per platform. They are not unique lifetime counts or verified share chains. Field presence does not establish accuracy.'),details);meta.className='dh-note';
}
async function loadSourceIngestion(){
  try{const response=await fetch('./source-ingestion-health.json?t='+Date.now(),{cache:'no-store',signal:AbortSignal.timeout(30000)});
    if(!response.ok)throw Error('HTTP '+response.status);const next=await response.json();
    if(next.schema_version!==1||!next.providers||!Array.isArray(next.stored_field_coverage)||!Array.isArray(next.native_share_latest_run))throw Error('Invalid source health');
    sourceIngestion=next;sourceIngestionError=false;
  }catch(e){sourceIngestion=null;sourceIngestionError=true;}renderSourceIngestion();
}
async function loadDailyCollectors(){
  loadSourceIngestion();
  try{const response=await fetch('./collector-health.json?t='+Date.now(),{cache:'no-store',signal:AbortSignal.timeout(30000)});
    if(!response.ok)throw Error('HTTP '+response.status);const next=await response.json();
    if(!Array.isArray(next.latest_run?.platforms)||!Array.isArray(next.history))throw Error('Invalid collector health');
    dailyCollector=next;dailyCollectorError=false;
  }catch(e){dailyCollector=null;dailyCollectorError=true;}renderDailyCollectors();
}
function renderCorpus(){
    const root=$('CorpusMount');
    if(!root)return;
    root.replaceChildren();
    const c=data.corpus_topic_summary;
    const valid=n=>Number.isSafeInteger(n)&&n>=0;
    const fields=['compatible_vector_posts','classified','unclassified_with_vector','source_eligible_keys','not_processed','changed_text','missing_vector','grouped_classified','ungrouped_classified'];
    const rows=c?.categories;
    if(!c||!fields.every(k=>valid(c[k]))||!Array.isArray(rows)||rows.length!==Object.keys(topicNames).length||new Set(rows.map(r=>r.id)).size!==rows.length||!rows.every(r=>Object.hasOwn(topicNames,r.id)&&['records','grouped_records','ungrouped_records'].every(k=>valid(r[k]))&&r.records===r.grouped_records+r.ungrouped_records)||rows.reduce((n,r)=>n+r.records,0)!==c.compatible_vector_posts||rows.find(r=>r.id==='uncategorized')?.records!==c.unclassified_with_vector||c.classified+c.unclassified_with_vector!==c.compatible_vector_posts||c.grouped_classified+c.ungrouped_classified!==c.classified){
        el('p',t('A teljes állomány összesítése nem áll rendelkezésre vagy nem ellenőrizhető. A csoportkatalógus ettől még használható.','Full corpus summary unavailable or inconsistent. The group catalogue remains available.'),root);return;
    }
    const grid=el('div',null,root);grid.className='nc-kpis';
    for(const [label,value] of [[t('Értékelt bejegyzések','Evaluated posts'),fmt(c.compatible_vector_posts)],[t('Témába sorolt','Topic-classified'),fmt(c.classified)],[t('Besorolási arány','Classification coverage'),share(c.classified,c.compatible_vector_posts)],[t('Csoporton kívüli besorolt','Classified outside groups'),fmt(c.ungrouped_classified)],[t('Téma nélküli értékelt','Evaluated without topic'),fmt(c.unclassified_with_vector)]]){
        const card=el('div',null,grid);card.className='nc-kpi';el('span',label,card);el('strong',value,card);
    }
    const note=el('p',t('A teljes állomány összesítése. A lenti dátum-, platform-, nyelv- és témaszűrők csak a narratívacsoportok katalógusára vonatkoznak.','Full corpus summary. Date, platform, language and topic filters below apply only to the narrative group catalogue.'),root);note.className='nc-note';
    const wrap=el('div',null,root);wrap.className='table-wrap';const tb=el('table',null,wrap),head=el('thead',null,tb),h=el('tr',null,head);
    [t('Témakategória','Topic'),t('Értékelt posztok','Evaluated posts'),t('Csoporttag','In groups'),t('Csoporton kívül','Outside groups'),t('Témacímkés csoportok','Topic-labelled groups'),t('Megnyitás','Open')].forEach(x=>el('th',x,h));
    const body=el('tbody',null,tb);
    const groupCounts={};for(const r of data.timelines){const k=r.label.topic;groupCounts[k]=(groupCounts[k]||0)+1;}
    const topics=rows.filter(r=>r.id!=='uncategorized').sort((x,y)=>y.records-x.records||x.id.localeCompare(y.id));
    const max=Math.max(1,...topics.map(r=>r.records));
    function row(info,unc=false){const tr=el('tr',null,body);if(unc)tr.className='nc-total';const nameCell=el('td',name(info.id),tr);if(!unc){const bar=el('div',null,nameCell);bar.className='nc-bar';const fill=el('span',null,bar);fill.style.width=(100*info.records/max)+'%';}
        for(const v of [info.records,info.grouped_records,info.ungrouped_records,groupCounts[info.id]||0])el('td',fmt(v),tr);
        const td=el('td',null,tr),actions=el('div',null,td);actions.className='nc-actions';
        const cat=el('button',t('Katalógus','Catalogue'),actions);cat.className='secondary-btn';cat.type='button';cat.onclick=()=>openCatalogue(info.id);
        const net=el('button',t('Háló','Network'),actions);net.className='secondary-btn';net.type='button';net.onclick=()=>showNetwork(info.id);
    }
    topics.forEach(r=>row(r));row(rows.find(r=>r.id==='uncategorized'),true);
    const foot=el('p',t('A csoporttagok száma a témába sorolt egyedi rekordok tagságát mutatja, a témacímkés csoportok száma a teljes csoport elsődleges témáját; a két mérőszám eltérhet. A besorolatlan sor külön megnyitható. A besorolás nem validált pontossági mérés és nem bizonyít információátadást.','In-group posts count topic-voted records in groups; topic-labelled groups count the primary topic of whole groups. These metrics may differ. Uncategorized records are separately accessible. Classification is not validated accuracy or proof of transmission.'),root);foot.className='nc-note';
    const excluded=el('p',t('Értékelésre jogosult rekordkulcsok','Eligible source record keys')+': '+fmt(c.source_eligible_keys)+' · '+t('Nem feldolgozott','Not processed')+': '+fmt(c.not_processed)+' · '+t('Változott szöveg','Changed text')+': '+fmt(c.changed_text)+' · '+t('Hiányzó vektor','Missing vector')+': '+fmt(c.missing_vector),root);excluded.className='nc-note';
    renderCorpusFocus(c,root);
}

function renderCorpusFocus(c,root){
    const f=c.semantic_focus_summary;
    const panel=el('div',null,root);panel.className='narrative-ai-context';
    el('h4',t('Teljes állomány · szemantikai fókusz','Full corpus · semantic focus'),panel);
    if(!f||f.method!=='corpus_semantic_focus_v1'||f.status!=='complete'){
        el('p',t('A teljes állomány fókuszvizsgálata még nem érhető el vagy a minőségkapu nem teljesült. Ez nem nulla találat.','Full-corpus focus review is not yet available or quality gate failed. This is not zero matches.'),panel);return;
    }
    const num=n=>Number.isSafeInteger(n)&&n>=0;
    const keys=['evaluated','with_focus','aligned','new_candidate','alternative','no_focus','grouped','ungrouped','grouped_with_focus','ungrouped_with_focus'];
    const valid=x=>x&&keys.every(k=>num(x[k]))&&x.evaluated===x.with_focus+x.no_focus&&x.evaluated===x.grouped+x.ungrouped&&x.with_focus===x.aligned+x.new_candidate+x.alternative&&x.with_focus===x.grouped_with_focus+x.ungrouped_with_focus;
    const cats=f.categories,focuses=f.focuses,old=new Map(c.categories.map(x=>[x.id,x]));
    if(!valid(f)||f.evaluated!==c.compatible_vector_posts||!Array.isArray(cats)||cats.length!==old.size||new Set(cats.map(x=>x.id)).size!==cats.length||!cats.every(x=>valid(x)&&old.has(x.id)&&x.evaluated===old.get(x.id).records&&x.grouped===old.get(x.id).grouped_records&&x.ungrouped===old.get(x.id).ungrouped_records)||!keys.every(k=>cats.reduce((n,x)=>n+x[k],0)===f[k])||!Array.isArray(focuses)||new Set(focuses.map(x=>x.id)).size!==focuses.length||!focuses.every(x=>typeof x.label_hu==='string'&&typeof x.label_en==='string'&&['records','grouped','ungrouped','aligned','new_candidate','alternative'].every(k=>num(x[k]))&&x.records===x.grouped+x.ungrouped&&x.records===x.aligned+x.new_candidate+x.alternative)||focuses.reduce((n,x)=>n+x.records,0)!==f.with_focus){
        el('p',t('A fókuszösszesítés nem ellenőrizhető; a korábbi adatok változatlanul elérhetők.','Focus summary is inconsistent; pre-existing data remain available.'),panel);return;
    }
    const grid=el('div',null,panel);grid.className='nc-kpis';
    for(const [label,value] of [[t('Fókuszra megvizsgált rekordok','Records evaluated for focus'),fmt(f.evaluated)],[t('Fókuszjelölttel','With focus candidate'),fmt(f.with_focus)+' ('+share(f.with_focus,f.evaluated)+')'],[t('Csoporton kívüli fókuszjelölt','Focus candidate outside groups'),fmt(f.ungrouped_with_focus)],[t('Besorolatlanból jelölt','Candidate from uncategorized'),fmt(f.new_candidate)],[t('Eltérő fókuszjelölt','Alternative focus candidate'),fmt(f.alternative)],[t('Nem elegendő jelzés','Insufficient signal'),fmt(f.no_focus)]]){
        const card=el('div',null,grid);card.className='nc-kpi';el('span',label,card);el('strong',value,card);
    }
    el('p',t('Tárolt adatbázissorok: ','Stored database rows: ')+(num(f.stored_source_rows)?fmt(f.stored_source_rows):'—')+' · '+t('Értékelésre jogosult rekordkulcs: ','Eligible record keys: ')+fmt(c.source_eligible_keys)+' · '+t('Kompatibilis vektorral: ','With compatible vector: ')+fmt(f.evaluated),panel);
    el('p',t('A meglévő többnyelvű AI-modell tárolt vektorait vizsgálja valamennyi értékelhető rekordra. A jelöltek nem módosítják a fő kategóriát, és nem jelentenek igazolt állítást vagy újraközlést. A nyers szövegek nem kerülnek új OpenAI-hívásba.','Uses the existing multilingual AI model’s stored vectors for all eligible records. Candidates do not change the main category or prove claims or reposts. No raw texts are sent in new OpenAI calls.'),panel);
    function makeTable(parent,headers,rows){const wrap=el('div',null,parent);wrap.className='table-wrap';const tbl=el('table',null,wrap),head=el('thead',null,tbl),h=el('tr',null,head),body=el('tbody',null,tbl);headers.forEach(x=>el('th',x,h));for(const r of rows){const tr=el('tr',null,body);r.forEach(x=>el('td',x,tr));}}
    const details=el('details',null,panel);details.open=true;el('summary',t('Fókuszjelöltek megoszlása','Focus candidate distribution'),details);
    makeTable(details,[t('Fókusz','Focus'),t('Rekord','Records'),t('Csoporttag','In groups'),t('Csoporton kívül','Outside groups'),t('Meglévő témával egyezik','Matches current topic'),t('Besorolatlanból','From uncategorized'),t('Eltér a témától','Alternative')],focuses.slice().sort((a,b)=>b.records-a.records||a.id.localeCompare(b.id)).map(x=>[t(x.label_hu,x.label_en),...['records','grouped','ungrouped','aligned','new_candidate','alternative'].map(k=>fmt(x[k]))]));
    const more=el('details',null,panel);el('summary',t('A tíz kategória és a besorolatlan állomány minőségi bontása','Quality breakdown by the ten categories and uncategorized'),more);
    makeTable(more,[t('Téma','Topic'),t('Értékelt','Evaluated'),t('Fókusszal','With focus'),t('Illeszkedő','Aligned'),t('Új jelölt','New candidate'),t('Eltérő','Alternative'),t('Nincs fókusz','No focus')],cats.map(x=>[name(x.id),...['evaluated','with_focus','aligned','new_candidate','alternative','no_focus'].map(k=>fmt(x[k]))]));
    el('p',t('A minőségkapu szintetikus kontrollokon alapul, a valós posztokon mért pontosság továbbra sincs validálva.','The quality gate uses synthetic controls; real-post accuracy is not yet validated.'),panel);
}

const share=(n,d)=>d?`${(100*n/d).toLocaleString(hu()?'hu-HU':'en-GB',{maximumFractionDigits:2})}%`:'—';
function explain(id,huText,enText){const panel=$(id).closest('.panel');let p=panel.querySelector('.v162-method');if(!p)p=el('p',null,panel);p.className='v162-method narrative-analysis-text';p.removeAttribute('data-hu');p.removeAttribute('data-en');p.textContent=t(huText,enText);}
function distribution(id,raw,total,kind){const omitted=raw.filter(([k])=>kind==='language'?langName(k)===t('Ismeretlen','Unknown')||k==='en':kind==='topic'?k==='uncategorized':k==='UNKNOWN');const visible=raw.filter(x=>!omitted.includes(x));const panel=$(id).closest('.panel');let note=panel.querySelector('.narrative-chart-note');if(!note){note=el('div');note.className='narrative-chart-note';$(id).parentElement.before(note);}note.replaceChildren();const groups={};for(const [k,v] of omitted){const label=kind==='language'?langName(k):name(k);groups[label]=(groups[label]||0)+v;}for(const [k,v] of Object.entries(groups))el('div',`${k}: ${fmt(v)} (${share(v,total)})`,note);chart(id,visible.map(([k,v])=>[kind==='language'?langName(k):name(k),v]),'bar',kind==='language'?t('Posztok','Posts'):t('Csoportok','Groups'));const top=visible[0],excluded=omitted.reduce((a,x)=>a+x[1],0);explain(id,`A szűrt minta ${fmt(total)} ${kind==='language'?'posztot':'csoportot'} tartalmaz. ${top?'A diagramon vezető kategória: '+(kind==='language'?langName(top[0]):name(top[0]))+' ('+fmt(top[1])+', '+share(top[1],total)+').':'Nincs ábrázolható kategória.'} A külön feltüntetett értékek összege ${fmt(excluded)}. Az arányok nevezője a teljes szűrt minta. A besorolás automatikus, nem igazolt tartalmi vagy földrajzi tény.`,`The filtered sample contains ${fmt(total)} ${kind==='language'?'posts':'groups'}. ${top?'The leading displayed category is '+(kind==='language'?langName(top[0]):name(top[0]))+' ('+fmt(top[1])+', '+share(top[1],total)+').':'No category to plot.'} Separately displayed values total ${fmt(excluded)}. Shares use the entire filtered sample. Labels are automated, not verified content or geographic facts.`);}
function aiTitle(r){const a=r?.ai_context;if(!['aggregate_narrative_ai_v1','aggregate_narrative_ai_v2','aggregate_narrative_ai_v3'].includes(a?.method)||!['supported','candidate'].includes(a.assessment))return '';const v=t(a.title_hu,a.title_en);return typeof v==='string'&&v.length<=120?(a.assessment==='candidate'?t('Javasolt fókusz: ','Suggested focus: '):'')+v:'';}
function aiReview(r){const a=r?.ai_context;if(!['aggregate_narrative_ai_v1','aggregate_narrative_ai_v2','aggregate_narrative_ai_v3'].includes(a?.method))return ['aggregate_narrative_ai_v2','aggregate_narrative_ai_v3'].includes(data?.ai_context_summary?.method)?t('AI-vizsgálatra vár','Awaiting AI review'):'';return a.assessment==='consistent'?t('Szemantikai összhang a meglévő témával','Semantic alignment with existing topic'):a.assessment==='review'?t('Ellenőrzendő témabetartozás','Topic requires review'):a.assessment==='insufficient'?t('Nincs egyértelmű tematikus fókusz','No clear thematic focus'):'';}
function renderAI(r,root){const title=aiTitle(r),review=aiReview(r);if(!title&&!review)return;const box=el('div',null,root);box.className='narrative-ai-context';el('strong',t('AI-támogatott értelmezés · jelölt','AI-assisted interpretation · candidate'),box);el('p',title||review,box);if(r.ai_context?.assessment==='candidate')el('p',t('Ellenőrzendő alternatív tematikus fókusz; az eredeti besorolás változatlan.','Alternative thematic focus for review; original classification unchanged.'),box);const basis=r.ai_context?.evidence_basis;if(basis)el('p',({semantic_focus:t('Több csoporttag szemantikai fókuszjelzése','Semantic focus signal across group members'),semantic_and_keyword:t('Szemantikai fókusz és kulcsszójelzés','Semantic focus and keyword signal'),semantic_theme_and_keyword:t('Szemantikai témakörnyezeti és kulcsszójelzés','Semantic theme and keyword signal')})[basis]||'',box);if(title&&Number.isSafeInteger(r.ai_context.cue_records))el('p',t('Tematikus kulcsszójelzés: ','Thematic keyword signal: ')+fmt(r.ai_context.cue_records)+' / '+fmt(r.posts),box);el('p',t('Összesített tematikus és szemantikai jelzések alapján, nem teljes szövegű AI-vizsgálat. Nem igazolt esemény vagy újraközlés.','Based on aggregate thematic and semantic signals, not full-text AI review. Not a verified event or repost.'),box);}
function renderAISummary(){let root=document.getElementById('narrativeAISummary');if(!root)return;root.replaceChildren();let a=data.ai_context_summary;if(!['aggregate_narrative_ai_v1','aggregate_narrative_ai_v2','aggregate_narrative_ai_v3'].includes(a?.method)){el('p',t('AI-értelmezés: az első futás még nem készült el.','AI interpretation: first run not yet available.'),root);return;}el('h4',t('AI-támogatott narratívaértelmezés','AI-assisted narrative interpretation'),root);if(['aggregate_narrative_ai_v2','aggregate_narrative_ai_v3'].includes(a.method)){let reviewed=a.reviewed_groups||0,all=a.groups||0,pct=all?Math.round(1000*reviewed/all)/10:0;el('strong',t('AI-lefedettség: ','AI coverage: ')+fmt(reviewed)+' / '+fmt(all)+' ('+pct+'%)',root);let track=el('div',null,root);track.className='nc-bar';let bar=el('span',null,track);bar.style.width=Math.max(0,Math.min(100,pct))+'%';el('p',[[t('Tematikus alcím','Topic subtitle'),a.supported],...(a.method==='aggregate_narrative_ai_v3'?[[t('Javasolt, ellenőrzendő fókusz','Suggested focus for review'),a.candidate]]:[]),[t('Szemantikai összhang','Semantic alignment'),a.consistent],[t('Ellenőrzendő','Review'),a.review],[t('Nem elegendő jelzés','Insufficient evidence'),a.insufficient],[t('Várakozik','Pending'),a.pending]].map(([k,v])=>k+': '+fmt(v)).join(' · '),root);el('p',t('AI által értékelt összesített profilok: ','Aggregate profiles reviewed by AI: ')+fmt(a.profiles_reviewed)+' / '+fmt(a.profiles_total)+' · '+t('Értékelt csoportokban szereplő rekordok: ','Records in reviewed groups: ')+fmt(a.reviewed_group_member_records)+' / '+fmt(a.group_member_records),root);if(a.method==='aggregate_narrative_ai_v3'){el('p',t('Szemantikai fókuszkonszenzus: ','Semantic focus consensus: ')+fmt(a.focus_consensus_groups)+' · '+t('Szemantikus fókuszon alapuló AI-alcímek és jelöltek: ','AI subtitles and candidates based on semantic focus: ')+fmt(a.semantic_focus_titles),root);const q=a.focus_audit;if(q?.method==='focus_probe_synthetic_v1'&&!q.error){el('p',t('Szintetikus minőségkapu: ','Synthetic quality gate: ')+(q.passed?t('megfelelt','passed'):t('nem felelt meg – fókuszpróba kikapcsolva','failed – focus probe disabled'))+' · '+t('Pozitív próba: ','Positive probe: ')+fmt(q.positive_correct)+'/'+fmt(q.positive_total)+' · '+t('Téves pozitív kontroll: ','False-positive controls: ')+fmt(q.negative_false_positive)+'/'+fmt(q.negative_total)+'. '+t('Nem valós adatbázis-validáció.','Not real-corpus validation.'),root);}else el('p',t('A fókuszpróba eredménye nem elérhető.','Focus probe result unavailable.'),root);el('p',t('API-hibák: ','API failures: ')+fmt(a.api_errors)+' · '+t('Érvénytelen válaszok: ','Invalid responses: ')+fmt(a.invalid_responses),root);}el('p',t('Azonos összesített profilok közös értelmezést kapnak. A teljes állomány szemantikai besorolása ettől külön mérőszám. Nem teljes posztonkénti AI-olvasás.','Identical aggregate profiles share one interpretation. Full corpus semantic classification is a separate metric. Not individual full-text AI review.'),root);const b=el('button',t('Minden narratíva megjelenítése','Show all narratives'),root);b.type='button';b.className='secondary-btn';b.onclick=()=>{$('Topic').value='all';page=0;render();$('Catalogue')?.scrollIntoView({block:'start'});};}else{el('p',[[t('Tematikus alcím','Topic subtitle'),a.supported],[t('Ellenőrzendő','Review'),a.review],[t('Nem egyértelmű','Unclear'),a.insufficient],[t('Várakozik','Pending'),a.pending],[t('Vizsgálati körön kívül','Outside review scope'),a.outside_scope]].map(([k,v])=>k+': '+fmt(v)).join(' · '),root);}if(a.api_available===false)el('p',t('AI-kulcs nem elérhető a futásban; a korábbi érvényes értelmezések megmaradnak.','AI key unavailable in this run; valid previous interpretations are retained.'),root);if(a.errors>0)el('p',t('Az AI-hívás hibát jelzett; a feldolgozatlan csoportok várakoznak.','An AI call failed; unprocessed groups remain pending.'),root);el('p',t('A meglévő kategóriák és csoporttagságok változatlanok.','Existing topics and group memberships are unchanged.'),root);}
function render(){if(!data)return;renderDailyHealth();renderPlatformNarratives();renderDailyCollectors();renderSourceIngestion();renderCorpus();renderAISummary();const from=$('From').value,to=$('To').value,q=$('Search').value.toLowerCase().trim();const rows=data.timelines.filter(r=>{const d=r.first_published_at.slice(0,10);return (!from||d>=from)&&(!to||d<=to)&&fields.every(f=>{const v=$(f).value;return v==='all'||(f==='Topic'&&v==='classified'?r.label.topic!=='uncategorized':f==='Platform'?v in counts(r,'platforms'):f==='Language'?v in counts(r,'languages'):r.label[f.toLowerCase()]===v);})&&(!q||[r.label.topic,r.label.region,name(r.label.topic),name(r.label.region),aiTitle(r),...Object.keys(counts(r,'keywords'))].join(' ').toLowerCase().includes(q));});
$('FilterNote').textContent=from&&to&&from>to?t('A kezdődátum későbbi a záródátumnál.','Start date is after end date.'):t('Teljes csoportok, első közzététel dátuma (UTC).','Whole groups, first publication date (UTC).');
const cross=rows.filter(r=>r.first_cross_platform_seconds!=null),lang=rows.filter(r=>r.first_cross_language_seconds!=null),posts=rows.reduce((s,r)=>s+r.posts,0);const metrics=[['first_repeat_seconds',t('Első ismétlődés mediánja','Median first repeat')],['first_cross_platform_seconds',t('Másik platformon','Another platform')],['first_cross_language_seconds',t('Másik ismert nyelven','Another known language')],['observed_lifespan_seconds',t('Megfigyelt élettartam','Observed lifespan')]];
const root=$('Kpis');root.replaceChildren();for(const [k,v] of [[t('Narratívajelöltek','Candidate groups'),fmt(rows.length)],[t('Kapcsolódó posztok','Grouped posts'),fmt(posts)],[t('Többplatformos','Cross-platform'),fmt(cross.length)],...metrics.map(([k,l])=>[l,duration(med(rows.map(r=>r[k])))])]){const a=el('article',null,root);a.className='kpi-card';el('span',k,a);el('strong',v,a);}
chart('FirstPlatformChart',ranked(rows,r=>[[r.first_platforms.length===1?r.first_platforms[0]:t('Egyidejű','Simultaneous'),1]]));
const flows=tally(rows,r=>r.first_platforms.length===1?Object.entries(r.platform_first_lag_seconds).filter(([p,v])=>v>0).map(([p])=>[`${name(r.first_platforms[0])} → ${name(p)}`,1]):[]);chart('FlowChart',flows);table('FlowTable',[t('Megfigyelt irány','Observed direction'),t('Csoportok','Groups')],flows);
chart('SpeedChart',metrics.map(([k,l])=>[`${l} (n=${rows.filter(r=>Number.isFinite(r[k])).length})`,med(rows.map(r=>r[k]))===null?null:med(rows.map(r=>r[k]))/60]),'bar',t('Perc','Minutes'));
distribution('LanguageChart',tally(rows,r=>Object.entries(counts(r,'languages'))),posts,'language');distribution('TopicChart',tally(rows,r=>[[r.label.topic,1]]),rows.length,'topic');distribution('RegionChart',tally(rows,r=>[[r.label.region,1]]),rows.length,'region');
const daily=tally(rows,r=>Object.entries(r.daily_posts)).sort((a,b)=>a[0].localeCompare(b[0]));chart('DailyChart',daily,'line',t('Posztok','Posts'));const peak=daily.slice().sort((a,b)=>b[1]-a[1])[0];
const first=ranked(rows,r=>[[r.first_platforms.length===1?r.first_platforms[0]:t('Egyidejű','Simultaneous'),1]])[0];
explain('FirstPlatformChart',`A szűrt mintában ${fmt(rows.length)} narratívajelölt szerepel. ${first?'A leggyakoribb első platform '+first[0]+' ('+fmt(first[1])+', '+share(first[1],rows.length)+').':'Nincs megfigyelés.'} A sorrend a közzétételi időn alapul. Az eltérő platformlefedettség befolyásolja az eredményt. Az első megfigyelés nem bizonyítja az eredeti forrást.`,`The filtered sample contains ${fmt(rows.length)} candidates. ${first?'The leading first platform is '+first[0]+' ('+fmt(first[1])+', '+share(first[1],rows.length)+').':'No observations.'} Order uses publication timestamps. Unequal platform coverage affects results. First observation does not establish origin.`);
explain('FlowChart',`${fmt(cross.length)} csoport (${share(cross.length,rows.length)}) többplatformos. ${flows.length?'A leggyakoribb sorrend '+flows[0][0]+' ('+fmt(flows[0][1])+' eset).':'Nincs irányított kapcsolat.'} Egy csoport több kapcsolatot is adhat. Az egyidejű első megjelenések nem adnak irányt. A sorrend nem bizonyít közvetlen átadást.`,`${fmt(cross.length)} groups (${share(cross.length,rows.length)}) span platforms. ${flows.length?'The most frequent order is '+flows[0][0]+' ('+fmt(flows[0][1])+' cases).':'No directed links.'} A group may contribute multiple links. Simultaneous first appearances have no direction. Order does not prove direct transfer.`);
explain('SpeedChart',`Az első ismétlődés mediánja ${duration(med(rows.map(r=>r.first_repeat_seconds)))}. A másik platformon való megjelenés mediánja ${duration(med(cross.map(r=>r.first_cross_platform_seconds)))} (${fmt(cross.length)} csoport). A nyelvi mutató ${fmt(lang.length)} csoporton alapul. A megfigyelt élettartam az első és utolsó poszt közötti idő. A mutatók eltérő mintákra vonatkoznak.`,`Median first repeat is ${duration(med(rows.map(r=>r.first_repeat_seconds)))}. Median appearance on another platform is ${duration(med(cross.map(r=>r.first_cross_platform_seconds)))} (${fmt(cross.length)} groups). The language metric uses ${fmt(lang.length)} groups. Observed lifespan spans first to last post. Metrics use different samples.`);
explain('DailyChart',`A kiválasztott csoportok ${fmt(posts)} posztja ${fmt(daily.length)} megfigyelt napon oszlik meg. ${peak?'A legaktívabb nap '+peak[0]+' ('+fmt(peak[1])+' poszt).':'Nincs napi adat.'} A dátumszűrés a csoport első megjelenésére vonatkozik. A későbbi posztok ezért a dátumhatáron túl is szerepelhetnek. A hiányzó nap nem bizonyít aktivitáshiányt.`,`The selected groups contain ${fmt(posts)} posts across ${fmt(daily.length)} observed days. ${peak?'The busiest day is '+peak[0]+' ('+fmt(peak[1])+' posts).':'No daily data.'} Date filters use the first group appearance. Later posts can therefore fall outside the selected dates. Missing days do not establish inactivity.`);
const sorted=rows.slice().sort((a,b)=>b.posts-a.posts||a.narrative_id.localeCompare(b.narrative_id));page=Math.min(page,Math.max(0,Math.ceil(sorted.length/25)-1));$('CatalogueCount').textContent=`${fmt(rows.length)} ${t('csoport','groups')}`;table('Catalogue',[t('Téma','Topic'),t('AI-fókusz','AI focus'),t('Régió','Region'),t('Kulcsszavak','Keywords'),t('Első nap','First day'),t('Posztok','Posts'),t('Platformok','Platforms'),t('Részletek','Details')],sorted.slice(page*25,page*25+25).map(r=>{const b=el('button',t('Megnyitás','Open'));b.type='button';b.className='secondary-btn';b.onclick=()=>{selected=r.narrative_id;$('Picker').value=selected;detail(r);$('Detail').scrollIntoView({block:'center'});};return [name(r.label.topic),aiTitle(r)||aiReview(r)||'—',name(r.label.region),Object.keys(counts(r,'keywords')).slice(0,5).join(', '),r.first_published_at.slice(0,10),r.posts,Object.keys(r.platform_first_lag_seconds).map(name).join(', '),groupActions(b,r)];}));const pg=$('Pagination');pg.replaceChildren();for(const [label,delta] of [[t('Előző','Previous'),-1],[t('Következő','Next'),1]]){const b=el('button',label,pg);b.type='button';b.className='secondary-btn';b.disabled=page+delta<0||(page+delta)*25>=sorted.length;b.onclick=()=>{page+=delta;render();};}el('span',` ${page+1} / ${Math.max(1,Math.ceil(sorted.length/25))}`,pg);
table('QualityTable',[t('Mutató','Metric'),t('Érték','Value')],[[t('Tematikusan besorolt csoport','Topic-labelled groups'),rows.filter(r=>r.label.topic!=='uncategorized').length],[t('Földrajzilag besorolt csoport','Region-labelled groups'),rows.filter(r=>r.label.region!=='UNKNOWN').length],[t('Ismeretlen nyelvű poszt','Unknown-language posts'),rows.reduce((s,r)=>s+(counts(r,'languages').unknown||0),0)],[t('Teljes begyűjtési időadat','Complete collection times'),rows.filter(r=>r.collection_time_complete).length],[t('Több ismert nyelv','Multiple known languages'),lang.length]]);renderLanguageEstimateSummary(data.language_estimate_summary);const picker=$('Picker');picker.replaceChildren();for(const r of sorted){const o=el('option',`${name(r.label.topic)}${aiTitle(r)?' · '+aiTitle(r):''} – ${name(r.label.region)} | ${Object.keys(counts(r,'keywords')).slice(0,3).join(', ')} | ${r.first_published_at.slice(0,10)} | ${r.posts} ${t('poszt','posts')}`,picker);o.value=r.narrative_id;}const chosen=sorted.find(r=>r.narrative_id===selected)||sorted[0];selected=chosen?.narrative_id||null;picker.disabled=!chosen;picker.value=selected||'';picker.onchange=()=>{selected=picker.value;detail(sorted.find(r=>r.narrative_id===selected));};detail(chosen);}
function estimateEntries(e){if(!e||!e.counts||typeof e.counts!=='object')return [];return Object.entries(e.counts).filter(([k,v])=>['ar','en','es','fr','ru','hu','other'].includes(k)&&Number.isSafeInteger(v)&&v>=5).sort((a,b)=>b[1]-a[1]);}
function estimateText(e){return estimateEntries(e).map(([k,v])=>`${k==='other'?t('Egyéb nyelv','Other language'):langName(k)}: ${fmt(v)}`).join(' · ');}
function renderLanguageEstimateSummary(e){const root=$('QualityTable');let box=document.getElementById('narrativeLanguageEstimateSummary');if(!box){box=el('div');box.id='narrativeLanguageEstimateSummary';root.after(box)}box.replaceChildren();if(!e||e.method!=='langdetect_aggregate_v1'){el('p',t('A becsült nyelvi összesítés még nem érhető el.','Estimated language summary not yet available.'),box);return;}el('h4',t('Becsült nyelvek · teljes narratívakatalógus','Estimated languages · full narrative catalogue'),box);el('p',`${t('Értékelhető hiányzó nyelvkód','Eligible missing language')}: ${fmt(e.eligible_unknown_records)} · ${t('Elfogadott becslés','Accepted estimates')}: ${fmt(e.accepted_estimates)} · ${t('Megjeleníthető csoportok','Displayable groups')}: ${fmt(e.groups_with_displayable_estimates)}`,box);el('p',estimateText(e)||t('Nincs megjeleníthető nyelvi cella.','No displayable language cell.'),box);el('p',t('A teljes katalógusra vonatkozó, nem a szűrők szerinti becslés. Az eredeti nyelvkódok és idővonalak változatlanok; az öt alatti cellák nem jelennek meg.','Full-catalogue estimate, not the filtered selection. Stored language labels and timelines remain unchanged; cells below five are not displayed.'),box);}
function renderGroupLanguageEstimate(r){const root=$('Detail');const e=r.language_estimate;if(!e||e.method!=='langdetect_aggregate_v1'||!estimateEntries(e).length)return;const d=el('div',null,root);el('h4',t('Becsült nyelvek a hiányzó nyelvkódokból','Estimated languages for missing labels'),d);el('p',estimateText(e),d);el('p',t('Kiegészítő összesítés, nem eredeti nyelvkód. A nem kijelzett értékek nem nullák; a pontos időadatok változatlanok.','Supplementary aggregate, not stored language labels. Omitted values are not zero; time metrics remain unchanged.'),d);}
function groupActions(button,r){const box=el('div');box.append(button);const net=el('button',t('Háló','Network'),box);net.type='button';net.className='secondary-btn';net.onclick=()=>showNetwork(r.label.topic,r.narrative_id);if(typeof r.narrative_id==='string'&&/^[a-f0-9]{64}$/.test(r.narrative_id)){const a=el('a',t('Kapcsolódó tartalmak','Related content'),box);a.className='secondary-btn';a.style.display='inline-block';a.style.marginLeft='6px';a.href='https://migration-case-intelligence.mikloshetzer.workers.dev/narrative?id='+encodeURIComponent(r.narrative_id);a.target='_blank';a.rel='noopener noreferrer';}return box;}
function detail(r){$('Detail').replaceChildren();$('Timeline').replaceChildren();if(!r){selected=null;el('p',t('Válassz egy narratívát.','Select a narrative.'),$('Detail'));charts.DetailChart?.destroy();delete charts.DetailChart;$('DetailChart').parentElement.hidden=true;return;}$('DetailChart').parentElement.hidden=false;el('h4',`${name(r.label.topic)} – ${name(r.label.region)}`,$('Detail'));renderAI(r,$('Detail'));if(typeof r.narrative_id==='string'&&/^[a-f0-9]{64}$/.test(r.narrative_id)){const a=el('a',t('Kapcsolódó tartalmak – védett nézet','Related content – protected view'),$('Detail'));a.href='https://migration-case-intelligence.mikloshetzer.workers.dev/narrative?id='+encodeURIComponent(r.narrative_id);a.target='_blank';a.rel='noopener noreferrer';}el('p',`${r.first_published_at} – ${r.last_published_at} | ${r.posts} ${t('poszt','posts')}`,$('Detail'));el('p',`${t('Első begyűjtés','First collection')}: ${r.first_collected_at||'—'} | ${t('Medián késés','Median delay')}: ${duration(r.median_collection_delay_seconds)}`,$('Detail'));renderGroupLanguageEstimate(r);for(const [p,v] of Object.entries(r.platform_first_lag_seconds).sort((a,b)=>a[1]-b[1]))el('p',`${name(p)}: ${new Date(Date.parse(r.first_published_at)+v*1000).toISOString()} (+${duration(v)})`,$('Timeline'));for(const [l,v] of Object.entries(r.language_first_lag_seconds).sort((a,b)=>a[1]-b[1]))el('p',`${langName(l)}: +${duration(v)}`,$('Timeline'));chart('DetailChart',Object.entries(r.hourly_posts).sort((a,b)=>Number(a[0])-Number(b[0])).map(([k,v])=>[`${k} h`,v]),'line',t('Posztok','Posts'));}
async function load(){if(busy)return;busy=true;loadDailyCollectors();try{const res=await fetch('./narrative-timelines.json?t='+Date.now(),{cache:'no-store',signal:AbortSignal.timeout(30000)});if(!res.ok)throw Error(`HTTP ${res.status}`);const next=await res.json();if(next.schema_version!=='1.0'||!Array.isArray(next.timelines)||next.clusters!==next.timelines.length||!next.timelines.every(r=>r.label?.counts&&r.platform_first_lag_seconds&&r.daily_posts&&r.hourly_posts&&r.first_platforms&&r.language_first_lag_seconds))throw Error('Invalid narrative schema');data=next;options();for(const f of [...fields,'From','To','Search','Reset'])$(f).disabled=false;$('Error').hidden=true;$('Status').textContent=`${t('Frissítve','Updated')}: ${data.generated_at}`;render();}catch(e){renderDailyHealth();$('Error').hidden=false;$('Error').textContent=`${t('Narratívaadatok nem tölthetők be','Narrative data unavailable')}: ${e.message}${data?' — '+t('Korábbi adatok','Previous data'):''}`;}finally{busy=false;}}
function init(){if(!$('Status'))return;for(const f of [...fields,'From','To','Search'])$(f).addEventListener(f==='Search'?'input':'change',()=>{page=0;render();});$('Reset').onclick=()=>{for(const f of fields)$(f).value=f==='Topic'?'classified':'all';for(const f of ['From','To','Search'])$(f).value='';page=0;render();};document.getElementById('refreshButton')?.addEventListener('click',load);for(const id of ['langHu','langEn'])document.getElementById(id)?.addEventListener('click',()=>setTimeout(()=>{if(data){options();render();}else {renderDailyCollectors();renderSourceIngestion();}},0));load();setInterval(load,300000);}
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init);else init();
})();
