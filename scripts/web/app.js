"use strict";

const $ = id => document.getElementById(id);
const fromMulti = new URLSearchParams(location.search).has("multi");
if (fromMulti) {
  $("brandName").hidden = true;
  $("multiBack").hidden = false;
}
const options = [...document.querySelectorAll('.options input[type="checkbox"]')];
const scrollChoices = [...document.querySelectorAll("#scrolls input")];
const mineChoices = [...document.querySelectorAll("#mineChannels input")];
const extraChannels = () => mineChoices.filter(item => item.checked);
const selected = () => options.filter(item => item.checked).map(item => item.value);
const phases = {
  idle: "待运行", checking: "检测中", running: "执行中", stopping: "停止中",
  stopped: "已停止", done: "已完成", error: "需检查"
};
const slimeStates = {
  checking: "正在检测", watching: "自动守候中", fighting: "优先攻击中",
  error: "守候暂停，请重新检测", offline: "服务离线", recovering: "正在恢复", restarting: "重启游戏中"
};
let state;
let sending = false;
let disconnected = false;
// 只记录本页主动选择的范围，查看其他窗口的执行进度不会开启卷轴。
let scrollMode = "free";

function showLogs(logs) {
  const list = $("logs");
  const atEnd = list.scrollHeight - list.scrollTop - list.clientHeight < 12;
  if (list.childElementCount > logs.length) list.replaceChildren();
  for (const entry of logs.slice(list.childElementCount)) {
    const row = document.createElement("li");
    const time = document.createElement("time");
    time.textContent = entry.time;
    row.className = entry.level;
    row.append(time, foodLogText(entry.message));
    list.append(row);
  }
  if (atEnd) list.scrollTop = list.scrollHeight;
  $("clear").disabled = !logs.length || sending || disconnected;
}

function render() {
  const { phase, ready, logs, watching } = state;
  const mines = watching === "mines";
  const dungeons = watching === "dungeons";
  const monitoring = mines || dungeons;
  const gold = watching === "gold";
  const food = watching === "food";
  const round = `第 ${state.food_loop || 1}/${state.food_loops || 1} 轮`;
  const collecting = gold || food;
  const restarting = state.restarting && phase !== "stopping";
  const recovering = restarting || (state.recovery > 0 && phase !== "stopping");
  const active = phase === "running" || phase === "stopping" || recovering;
  // 手动游玩遇到奇遇时暂缓新操作，已有任务的停止按钮仍然可用。
  const fighting = !active && state.slime_status === "fighting";
  const busy = sending || disconnected || (phase === "checking" && !recovering) || phase === "stopping";
  const locked = active || busy;
  const chosen = selected();
  const n = chosen.length;
  const commission = $("commission").checked;
  if (!commission) scrollMode = "free";
  const mode = active && !watching ? state.scroll_mode : scrollMode;
  $("scrolls").hidden = !commission;
  $("scrolls").disabled = locked || !commission;
  for (const choice of scrollChoices) choice.checked = choice.value === mode;
  $("scrollNote").textContent = mode === "free" ? "只提交已达标的委托，不合成、不采集、不打怪。" :
    "先交成品，能合成就用背包材料合成，否则去地图采集。免费次数用完后每单用 1 张卷轴。托管耗体力，采集可能超出预估。";
  // 调整勾选项时，不把上一轮的进度显示在新任务上。
  const same = n === state.selected.length && chosen.every(item => state.selected.includes(item))
    && (!commission || mode === state.scroll_mode);
  const showRun = !watching && same && phase !== "idle" && phase !== "checking";
  const results = showRun ? state.results : {};
  const elapsed = watching || showRun ? state.elapsed : 0;
  const completed = food ? state.food_scanned : gold ? state.hits :
    Object.values(results).filter(item => item.status === "done").length;
  const total = food ? state.food_total : gold ? state.gold_total : n;
  const pad = value => String(value).padStart(2, "0");

  const displayPhase = !watching && !same && phase === "done" ? "idle" : phase;
  const status = disconnected ? "离线" : restarting ? "重启游戏中" : recovering ? "恢复中" :
    food && !total && phase === "running" ? "定位中" :
    collecting && phase === "running" ? "采集中" :
    monitoring && phase === "running" ? "监视中" : phases[displayPhase];
  document.body.dataset.phase = disconnected ? "error" : restarting ? "checking" : displayPhase;
  $("phase").textContent = food && !restarting ? `${status} · ${round}` : status;
  $("device").textContent = disconnected ? "服务离线" : restarting ? "重启游戏中" : recovering ? "正在恢复" : phase === "checking" ? "正在检测" :
    ready || active ? "MuMu 已连接" : "重新检测";
  $("check").dataset.ready = (ready || active) && !disconnected && !recovering;
  $("check").disabled = (locked || fighting) && !disconnected;
  renderRole($("roleBinding"), state, locked || fighting || !state.device);
  checkRoleDialog();
  $("address").textContent = "MuMu  ·  " + (state.device || "等待连接 0 号实例");
  if (fromMulti || state.instance) {
    const label = "MuMu " + (state.instance ?? 0);
    $("instanceTitle").textContent = label + " · 任务控制台";
    document.title = label + " · 杖剑助手";
  }
  $("selectAll").disabled = locked;
  $("selectAll").textContent = n === options.length ? "取消全选" : "全选";
  for (const option of options) {
    option.disabled = locked;
    const result = results[option.value];
    const badge = option.closest("label").querySelector(".result");
    badge.textContent = !result ? "" : result.status === "done" ?
      (result.count ? (option.value === "commission" ? "已提交 " : "已领取 ") + result.count + " 项" : "已检查") :
      active ? "执行中…" : "未完成";
  }

  $("statusLabel").textContent = food ? "本轮已扫视野" : gold ? "金矿进度" :
    dungeons ? "大佬带副本" : mines ? "大矿监视" : "已完成任务";
  $("tasksDone").hidden = monitoring;
  $("watchStatus").hidden = !monitoring;
  $("watchStatus").textContent = monitoring ? status : "";
  $("countLabel").textContent = food ? "累计采集" : gold ? "剩余次数" :
    dungeons ? "确认通关" : mines ? "点击分享" : "领取与提交";
  $("countUnit").textContent = watching ? " 次" : " 项";
  $("progress").hidden = monitoring;
  $("done").textContent = completed;
  $("total").textContent = collecting && !total ? "—" : total;
  $("progress").max = total || 1;
  $("progress").value = completed;
  $("rewards").textContent = gold ? (total ? total - completed : "—") :
    monitoring || food ? state.hits : Object.values(results).reduce((sum, item) => sum + item.count, 0);
  $("elapsed").textContent = pad(Math.floor(elapsed / 60)) + ":" + pad(elapsed % 60);
  $("lastMineCheck").textContent = mines && state.mine_checked ? `上次巡查 ${state.mine_checked}` : "";
  showLogs(logs);
  // 同一设备只运行一项任务。其他窗口先接管时关闭尚未确认的设置。
  $("gold").disabled = locked || fighting;
  $("food").disabled = locked || fighting;
  $("dungeons").disabled = locked || fighting;
  $("dungeonNote").textContent = dungeons && active ?
    dungeonSummary(state.dungeon_targets, state.dungeon_claim_rewards) : "界域组队 · 可从当前进度接管";
  checkDungeonDialog();
  $("foodStart").disabled = $("food").disabled || !$("foodLoops").validity.valid;
  if ($("foodDialog").open && $("food").disabled) $("foodDialog").close();
  if (food && active) $("foodMap").value = state.food_map;
  const mapName = $("foodMap").selectedOptions[0].textContent;
  $("foodLast").textContent = state.food_last ? `最近采集 ${state.food_last}` : `${mapName} · 食材和宝石`;
  if (!sending) $("mines").checked = mines && phase === "running";
  $("mines").disabled = busy || fighting || (active && !mines) || (recovering && phase !== "running");
  $("mineChannels").disabled = locked;
  const action = $("action");
  action.classList.toggle("stop", active);
  action.disabled = busy || fighting || (!n && ready && !active);
  const stopLabel = recovering ? "停止恢复" : collecting ? "停止采集" : monitoring ? "停止监视" : "停止执行";
  action.querySelector("span").textContent = active ? (phase === "stopping" ? "正在停止" : stopLabel) :
    ready || phase === "checking" ? "开始执行" : "重新检测";
  $("actionIcon").setAttribute("d", active ? "M5 5h14v14H5Z" : "M6 4Q6 2 8 3L21 11Q22 12 21 13L8 21Q6 22 6 20Z");
  const channels = extraChannels().map(item => item.labels[0].textContent).join("、");
  $("subtitle").textContent = disconnected ? "本地服务已断开，请重新启动助手" :
    phase === "stopping" ? "正在停止，请稍候…" :
    restarting ? "重启游戏中 · " + (logs.at(-1)?.message || "正在恢复连接") :
    recovering ? `正在恢复（第 ${state.recovery}/3 次），详见运行日志` :
    state.slime_status === "fighting" ? "正在优先攻击星光史莱姆，请稍候…" :
    active && food ? `${mapName} · ${state.food_optimize ? "优化搜索 · " : ""}${round} · ${total ? `已扫描 ${completed} / ${total} 个视野` : "正在定位地图边界…"}` :
    active && gold ? (total ? `采集金矿 · 已完成 ${completed} / ${total} 次` : "正在确认金矿采集次数…") :
    active && mines ? (channels ? `常驻界域，每分钟检查${channels}` : "仅监视界域频道的大矿分享") :
    mines && phase === "done" ? "已达到每周采集上限，监视结束。" :
    active && dungeons ? `大佬带副本 · 已选 ${state.dungeon_targets.length} 组` :
    active ? "正在执行任务，可将 MuMu 最小化" :
    phase === "checking" ? "正在检测模拟器和游戏画面…" :
    !ready ? "自动领奖前请回家园并重新检测" :
    mode !== "free" ? `卷轴 · ${mode === "bounty" ? "仅重金悬赏" : "全部委托"}` :
    n ? "已选 " + n + " 项任务，按顺序执行一轮" : "请先选择要执行的任务";
}

function notice(message) {
  $("notice").textContent = message;
  $("notice").hidden = !message;
}

async function refresh() {
  if (sending) return;
  try {
    const response = await fetch("/api/status");
    if (!response.ok) throw new Error("无法读取运行状态");
    const data = await response.json();
    if (sending) return;
    // 空闲期间保留本页选择，监视时显示服务端实际检查的频道。
    if (!state || (data.watching === "mines" && ["running", "stopping"].includes(data.phase))) {
      for (const item of mineChoices) item.checked = data.mine_channels.includes(item.value);
    }
    if (!state || (data.watching === "food" && ["running", "stopping"].includes(data.phase))) {
      $("foodOptimize").checked = Boolean(data.food_optimize);
    }
    // 独立采集和大矿监视不会改动本页的任务选择。
    if (!data.watching && (!state || data.phase === "running" || data.phase === "stopping" ||
      (state.phase === "running" && !state.watching))) {
      for (const item of options) item.checked = data.selected.includes(item.value);
    }
    if (!state || data.phase !== state.phase || data.error !== state.error || disconnected) {
      notice([data.error, data.ocr_warning].filter(Boolean).join(" "));
    }
    disconnected = false;
    state = data;
    render();
  } catch (error) {
    disconnected = true;
    notice("无法连接本地助手，请确认服务正在运行。 " + error.message);
    if (state) render();
  }
  const slime = $("slimeStatus");
  const status = disconnected ? "offline" : state.restarting ? "restarting" : state.recovery ? "recovering" : state.slime_status;
  if (slime.dataset.state !== status) {
    slime.dataset.state = status;
    slime.textContent = slimeStates[status];
  }
}

async function send(command, data = {}) {
  if (sending || !state) return;
  sending = true;
  render();
  try {
    const response = await fetch("/api/" + command, {
      method: "POST", headers: {"Content-Type": "application/json", "X-MuMu-Device": state.device},
      body: JSON.stringify(data)
    });
    if (!response.ok) notice((await response.json()).error);
  } catch (error) {
    notice("请求未确认，请查看运行状态。 " + error.message);
  } finally {
    sending = false;
    await refresh();
  }
}

$("selectAll").onclick = () => {
  const all = selected().length === options.length;
  for (const option of options) option.checked = !all;
  render();
};
for (const option of options) option.onchange = render;
for (const choice of scrollChoices) {
  choice.onchange = () => {
    scrollMode = choice.value;
    render();
  };
}
$("check").onclick = () => disconnected || !state ? refresh() : send("check");
$("roleBinding").onclick = () => chooseRole($("roleBinding"), state);
$("clear").onclick = () => send("clear");
$("help").onclick = () => $("guide").showModal();
$("dismiss").onclick = () => $("guide").close();
$("gold").onclick = () => send("gold", { use_stamina: true });
$("dungeons").onclick = () => chooseDungeons($("dungeons"), null, data => send("dungeons", data));
$("food").onclick = () => $("foodDialog").showModal();
$("foodLoops").oninput = render;
$("foodCancel").onclick = () => $("foodDialog").close();
$("foodStart").onclick = () => {
  if (!$("foodLoops").validity.valid) return;
  $("foodDialog").close();
  const data = { map: $("foodMap").value, loops: $("foodLoops").valueAsNumber };
  if ($("foodOptimize").checked) data.optimize = true;
  return send("food", data);
};
$("mines").onchange = () => {
  if (!$("mines").checked) return send("stop");
  return send("mines", { channels: ["realm", ...extraChannels().map(item => item.value)] });
};
$("action").onclick = () => {
  if (state.phase === "running" || state.recovery || state.restarting) return send("stop");
  if (!state.ready) return send("check");
  return send("start", { pages: selected(), scroll_mode: $("commission").checked ? scrollMode : "free" });
};

refresh();
setInterval(refresh, 1000);
