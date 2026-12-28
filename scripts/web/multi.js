"use strict";

const $ = id => document.getElementById(id);
const cards = () => [...$("devices").children];
const phases = {
  idle: "空闲", checking: "检测中", running: "运行中", stopping: "停止中",
  stopped: "已停止", done: "已完成", error: "需检查"
};
const slime = {checking: "检测中", watching: "守候中", fighting: "优先攻击中", error: "已暂停"};
const modes = {food: "每日采集食材", gold: "金矿托管", mines: "每周采集大矿", dungeons: "大佬带副本"};
const tasks = ["start", "food", "gold", "mines", "dungeons"];
const channels = {realm: "界域", guild: "公会", private: "私聊"};
let offline = true;
let polling = false;

async function request(url, data) {
  const response = await fetch(url, data && {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data)
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "服务请求失败");
  return result;
}

// 每张卡片保留自己的表单。每次接入或更新状态都不替用户勾选消耗项。
function plan(card) {
  const checked = group => [...card.querySelectorAll(group + " input:checked")].map(el => el.value);
  const command = card.querySelector(".plan").value;
  let data = {}, cost = "";
  if (command === "start") {
    const pages = checked(".pages");
    const commission = pages.includes("commission");
    const scroll_mode = commission ? card.querySelector(".scrolls").value : "free";
    if (commission) cost = scroll_mode === "free" ? "用免费次数提交，可能交出背包材料" :
      (scroll_mode === "all" ? "全部委托" : "仅重金悬赏") + "可消耗材料、体力及委托卷轴";
    data = {pages, scroll_mode};
  } else if (command === "mines") {
    data.channels = ["realm", ...checked(".channels")];
  } else if (command === "food") {
    data = {map: "ignis", loops: card.querySelector(".food-loops").valueAsNumber};
    if (card.querySelector(".food-optimize").checked) data.optimize = true;
  } else if (command === "dungeons") {
    data = card.dungeonPlan ?? {targets: [], claim_rewards: false};
    if (data.claim_rewards) cost = "副本通关后领奖，每次扣 1 次当日额度，不购买";
  } else if (command === "gold") {
    data.use_stamina = true;
    cost = "采金矿，用完当前可用体力";
  }
  return {command, data, cost};
}

function describe(state) {
  if (!state) return ["等待接入", "请先在模拟器中打开游戏"];
  if (state.phase === "checking") return ["检测游戏画面", "等待模拟器响应"];
  if (state.watching === "food") {
    const round = `第 ${state.food_loop || 1}/${state.food_loops || 1} 轮`;
    const task = state.food_optimize ? modes.food + " · 优化搜索" : modes.food;
    return [task, `${round} · 本轮已扫 ${state.food_scanned} / ${state.food_total || "—"} 个视野 · 累计采集 ${state.hits} 次`,
      state.food_scanned, state.food_total];
  }
  if (state.watching === "gold") {
    return [modes.gold, `普通金矿 ${state.hits} / ${state.gold_total || "—"} 次`, state.hits, state.gold_total];
  }
  if (state.watching === "mines") {
    const status = state.phase === "done" ? "已达到每周采集上限" : state.mine_channels.map(c => channels[c]).join("、");
    return [modes.mines, `${status} · 点击分享 ${state.hits} 次`];
  }
  if (state.watching === "dungeons") {
    const selection = dungeonSummary(state.dungeon_targets, state.dungeon_claim_rewards);
    return [modes.dungeons, `确认通关 ${state.hits} 次 · ${selection}`];
  }
  const results = Object.values(state.results);
  if (state.phase === "running" || results.length) {
    const done = results.filter(item => item.status === "done").length;
    const total = state.selected.length;
    const hits = results.reduce((n, item) => n + item.count, 0);
    return ["领取任务奖励", `已检查 ${done} / ${total} 项 · 领取与提交 ${hits} 项`, done, total];
  }
  return ["暂无任务", state.ready ? "已识别家园，可领取任务奖励" : "领取任务奖励前请回家园检测"];
}

function render(card) {
  const find = selector => card.querySelector(selector);
  const {index, name, device, state, url, error} = card.instance;
  const phase = state?.phase;
  const restarting = state?.restarting && phase !== "stopping";
  const active = phase === "running" || phase === "checking" || state?.recovery > 0 || restarting;
  const fighting = state?.slime_status === "fighting";
  const {command, data, cost} = plan(card);
  const check = !active && ((phase === "error" && command !== "dungeons") || state?.slime_status === "error" ||
    (command === "start" && !state?.ready));
  const noPages = command === "start" && !data.pages.length;
  const invalidLoops = command === "food" && !find(".food-loops").validity.valid;
  const noDungeons = command === "dungeons" && !data.targets.length;
  const [task, metric, done, total] = describe(state);
  const elapsed = state?.elapsed || 0;
  const last = state?.logs.at(-1);
  card.dataset.phase = offline || error ? "error" : restarting ? "checking" : phase || "offline";
  find(".number").textContent = String(index).padStart(2, "0");
  find("h3").textContent = name || "MuMu " + index;
  find(".address").textContent = device;
  find(".phase").textContent = offline ? "服务离线" : error ? "连接异常" :
    restarting ? "重启游戏中" : state?.recovery && phase !== "stopping" ? "恢复中" : phases[phase] || "未接入";
  find(".task").textContent = task;
  find(".metric").textContent = metric;
  find("time").textContent = elapsed ? Math.floor(elapsed / 60) + ":" + String(elapsed % 60).padStart(2, "0") : "";
  const progress = find("progress");
  progress.hidden = !total;
  progress.max = total || 1;
  progress.value = done || 0;
  find(".slime-state").textContent = "星光史莱姆 · " + (slime[state?.slime_status] || "未接入");
  find("a").hidden = !state;
  find("a").href = url;
  find(".recent").textContent = last ? last.time + "　" + foodLogText(last.message) : "";
  const failure = card.failure || error || (phase === "error" && state.error);
  find(".recent").hidden = !!failure && last?.message === failure;
  find(".failure").hidden = !failure;
  find(".failure").textContent = failure || "";

  const locked = offline || card.pending || phase === "stopping";
  renderRole(find(".role-binding"), state, locked || active || fighting || error);
  find(".settings").hidden = !state || active || phase === "stopping";
  find(".settings").disabled = locked || fighting;
  find(".pages").hidden = command !== "start";
  find(".scrolls").hidden = command !== "start" || !data.pages.includes("commission");
  find(".channels").hidden = command !== "mines";
  find(".loop-setting").hidden = command !== "food";
  find(".dungeon-setting").hidden = command !== "dungeons";
  find(".dungeon-setting button").textContent = card.dungeonPlan ? "修改副本" : "选择副本";
  find(".dungeon-setting span").textContent = card.dungeonPlan ?
    dungeonSummary(card.dungeonPlan.targets, card.dungeonPlan.claim_rewards) : "";
  const button = find(".primary");
  button.classList.toggle("stop", active);
  button.textContent = card.pending ? "处理中…" : phase === "stopping" ? "停止中" : !state ? "接入设备" :
    restarting ? "停止恢复" : active ? "停止任务" : check ? "重新检测" : "启动任务";
  button.disabled = locked || Boolean(state && !active && (fighting || (!check && (!command || noPages || invalidLoops || noDungeons))));
  find(".hint").textContent = !state || active || phase === "stopping" ? "" :
    fighting ? "正在处理星光史莱姆，战后可启动任务。" :
    check ? (command === "start" && !state.ready ? "请回到家园，关闭弹窗后重新检测。" : "请检查游戏画面后重新检测。") :
    noPages ? "请至少选择一项奖励。" :
    noDungeons ? "请先选择要加入的副本和难度。" :
    command === "dungeons" ? cost || "从当前画面接管，队长 1 分 30 秒未开本自动退队。" :
    invalidLoops ? "循环次数请输入 1 到 999 之间的整数。" :
    command === "food" && data.optimize ? "只查 0、1 号采集过的区域，可能漏掉新位置。" :
    command === "food" ? "每轮沿全图路线采集食材和宝石，四种采集物都达到上限后提前结束。" : cost;
  card.command = !state ? "connect" : active ? "stop" : check ? "check" : command;
}

function eligible(action) {
  return cards().filter(card => !card.querySelector(".primary").disabled &&
    (action === "stop" ? card.command === "stop" : tasks.includes(card.command)));
}

function updateButtons() {
  for (const action of ["start", "stop"]) {
    const count = eligible(action).length;
    const button = $(action + "All");
    button.disabled = count === 0;
    button.querySelector("span").textContent = (action === "start" ? "全部启动" : "全部停止") +
      (count ? ` (${count})` : "");
  }
}

async function run(targets) {
  const costs = [];
  for (const card of targets) {
    const {index, name} = card.instance;
    const {command, cost} = plan(card);
    if (cost && card.command === command) costs.push(`MuMu ${index} · ${name}  ${cost}`);
  }
  if (costs.length && !confirm("本次操作会消耗游戏资源，确认启动？\n\n" + costs.join("\n"))) return;
  await Promise.all(targets.map(async card => {
    const {index, device} = card.instance;
    const command = card.command;
    const body = {device};
    if (command !== "connect") body.data = command === "stop" || command === "check" ? {} : plan(card).data;
    card.pending = true;
    card.failure = "";
    render(card);
    try {
      const result = await request(`/api/${index}/${command}`, body);
      if (!result.ok) throw new Error(result.error || "未确认执行结果，请检查设备状态。");
      if (tasks.includes(command)) {
        // 已启动的任务退出批量选择，完成后不会被下一次“全部启动”重复执行。
        card.querySelector(".plan").value = "";
        card.querySelector(".scrolls").value = "free";
        card.dungeonPlan = null;
      }
    } catch (error) {
      card.failure = error.message;
    } finally {
      card.pending = false;
    }
  }));
  await refresh();
}

function createCard() {
  const card = $("deviceCard").content.firstElementChild.cloneNode(true);
  const roleButton = card.querySelector(".role-binding");
  roleButton.onclick = () => chooseRole(roleButton, card.instance.state, card.instance.index);
  card.dungeonPlan = null;
  const dungeonButton = card.querySelector(".dungeon-setting button");
  dungeonButton.onclick = () => chooseDungeons(dungeonButton, card.dungeonPlan, selection => {
    card.dungeonPlan = selection;
    card.onchange();
  }, card.instance.index);
  card.querySelector(".primary").onclick = () => run([card]);
  card.onchange = () => {
    if (card.querySelector(".plan").value !== "dungeons") card.dungeonPlan = null;
    if (!card.querySelector('[value="commission"]').checked || card.querySelector(".plan").value !== "start") {
      card.querySelector(".scrolls").value = "free";
    }
    card.failure = "";
    render(card);
    updateButtons();
  };
  // 实时更新本台和批量按钮，不必等数字输入框失去焦点。
  card.querySelector(".food-loops").oninput = card.onchange;
  $("devices").append(card);
  return card;
}

async function refresh() {
  if (polling) return;
  polling = true;
  try {
    const {instances, error, ocr_warning} = await request("/api/instances");
    offline = false;
    const previous = cards();
    for (const instance of instances) {
      // 同一索引的 ADB 地址变更时丢弃旧选择，防止把操作交给另一台模拟器。
      const card = previous.find(c => c.instance.index === instance.index && c.instance.device === instance.device)
        || createCard();
      if (card.instance?.state && !instance.state) {
        card.querySelector(".plan").value = "";
        card.querySelector(".scrolls").value = "free";
        card.querySelector(".food-loops").value = "1";
        card.dungeonPlan = null;
      }
      // 空闲时保留每台设备尚未提交的选择。
      if (!card.instance?.state || !instance.state ||
          (instance.state.watching === "food" && ["running", "stopping"].includes(instance.state.phase))) {
        card.querySelector(".food-optimize").checked = Boolean(instance.state?.food_optimize);
      }
      card.instance = instance;
      render(card);
    }
    for (const card of previous) if (!instances.includes(card.instance)) card.remove();
    const connected = instances.filter(i => i.state).length;
    const running = instances.filter(i => i.state?.phase === "running" || i.state?.restarting).length;
    $("summary").textContent = `发现 ${instances.length} 台 · 已接入 ${connected} 台 · 运行中 ${running} 台`;
    $("notice").textContent = [error, ocr_warning].filter(Boolean).join(" ");
    $("notice").hidden = !error && !ocr_warning;
    $("empty").hidden = Boolean(instances.length || error);
  } catch (error) {
    offline = true;
    $("notice").hidden = false;
    $("notice").textContent = "无法更新设备列表。 " + error.message;
    $("summary").textContent = "设备状态暂不可用";
    for (const card of cards()) render(card);
  } finally {
    polling = false;
    checkRoleDialog();
    checkDungeonDialog();
    updateButtons();
  }
}

$("refresh").onclick = async () => {
  $("refresh").disabled = true;
  try {
    await request("/api/refresh", {});
    await refresh();
  } catch (error) {
    $("notice").hidden = false;
    $("notice").textContent = "重新发现失败。 " + error.message;
  } finally {
    $("refresh").disabled = false;
  }
};
$("startAll").onclick = () => run(eligible("start"));
$("stopAll").onclick = () => {
  const targets = eligible("stop");
  const lines = targets.map(({instance: {index, name, state}}) =>
    `MuMu ${index} · ${name}  ${describe(state)[0]}`);
  const warning = targets.some(card => card.instance.state.watching === "food") ?
    "\n\n食材任务停止后无法从控制台自动续扫，再次启动会从头扫描。" : "";
  if (lines.length && confirm("确认停止以下任务？\n\n" + lines.join("\n") + warning)) run(targets);
};
// 重新打开已在运行的控制台时，也发现后来启动的模拟器。
$("refresh").click();
setInterval(refresh, 2000);
