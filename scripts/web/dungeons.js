"use strict";

// 单开直接启动，多开先保存到所属设备卡片。弹窗只编辑当前这份选择。
const dungeonDialog = document.createElement("dialog");
dungeonDialog.id = "dungeonDialog";
dungeonDialog.setAttribute("aria-labelledby", "dungeonHeading");
dungeonDialog.setAttribute("aria-describedby", "dungeonHelp");
dungeonDialog.innerHTML = `
  <h2 id="dungeonHeading"></h2>
  <p id="dungeonHelp">可从队伍等待、准备、战斗或结算画面开始。未入队时在界域查找招募。只接受、结算下方选中的副本和难度。通关后自动点赞并留队，队长 1 分 30 秒未开本则退队回界域。</p>
  <datalist id="dungeonNames"><option value="炎狱王座"></option></datalist>
  <template id="dungeonRow">
    <div class="dungeon-row">
      <div class="dungeon-name">
        <input type="text" list="dungeonNames" placeholder="选择或输入副本名" aria-label="副本名称"
          pattern="[一-鿿A-Za-z0-9]{2,12}" autocomplete="off" required>
        <button type="button" aria-label="移除副本" title="移除副本">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6"/></svg>
        </button>
      </div>
      <div class="dungeon-levels" role="group" aria-label="副本难度，可多选">
        <label><input type="checkbox" value="普通">普通</label>
        <label><input type="checkbox" value="困难">困难</label>
        <label><input type="checkbox" value="噩梦">噩梦</label>
        <label><input type="checkbox" value="炼狱">炼狱</label>
      </div>
    </div>
  </template>
  <div id="dungeonRows"></div>
  <div class="dungeon-edit">
    <button type="button" id="addDungeon">＋ 添加副本</button>
    <span id="dungeonCount"></span>
  </div>
  <small id="dungeonHint" role="status"></small>
  <div class="dungeon-reward">
    <label><input type="checkbox" id="dungeonClaim" aria-describedby="dungeonRewardHint">通关后领取奖励</label>
    <small id="dungeonRewardHint">每局用 1 次已有的每日领奖次数，不购买。未勾选或次数用完时跳过领奖，仍会留队。</small>
  </div>
  <div class="dungeon-actions">
    <button type="button" id="dungeonCancel">取消</button>
    <button type="button" id="dungeonSave" disabled></button>
  </div>`;
document.body.append(dungeonDialog);

function dungeonGroups(targets) {
  const groups = new Map();
  for (const {name, difficulty} of targets) {
    if (!groups.has(name)) groups.set(name, []);
    groups.get(name).push(difficulty);
  }
  return groups;
}

function dungeonSummary(targets, claimRewards) {
  const names = [...dungeonGroups(targets)].map(([name, levels]) => name + " · " + levels.join("/")).join("，");
  return (claimRewards ? "通关领奖" : "不领奖") + " · " + names;
}

function chooseDungeons(trigger, plan, onConfirm, instance) {
  const rows = document.getElementById("dungeonRows");
  const save = document.getElementById("dungeonSave");
  const add = document.getElementById("addDungeon");
  const claim = document.getElementById("dungeonClaim");
  // 每次打开都从当前设备已保存的选择读取，不沿用上一台的领奖设置。
  const targets = plan?.targets ?? [];
  claim.checked = plan?.claim_rewards ?? false;
  const multi = instance !== undefined;
  document.getElementById("dungeonHeading").textContent = (multi ? "MuMu " + instance + " · " : "") + "大佬带副本";
  save.textContent = multi ? "保存选择" : "从当前画面开始";
  dungeonDialog.trigger = trigger;
  rows.replaceChildren();

  function selection() {
    const choices = [];
    const names = new Set();
    let hint = rows.childElementCount ? "" : "请添加一个副本。";
    for (const row of rows.children) {
      const input = row.querySelector('input[type="text"]');
      const name = input.value;
      const levels = row.querySelectorAll("input:checked");
      if (!input.validity.valid) hint = "副本名需填 2 至 12 个汉字、字母或数字。";
      else if (names.has(name)) hint = "副本名重复，请在同一行勾选多个难度。";
      else if (!levels.length) hint ||= "每个副本至少选择一个难度，可多选。";
      names.add(name);
      for (const level of levels) choices.push({name, difficulty: level.value});
    }
    if (choices.length > 12) hint = "最多选择 12 组副本和难度，请取消部分勾选。";
    document.getElementById("dungeonCount").textContent = "已选 " + choices.length + " / 12 组";
    document.getElementById("dungeonHint").textContent = hint;
    add.disabled = rows.childElementCount >= 12 || choices.length >= 12;
    save.disabled = Boolean(hint);
    return choices;
  }

  function addRow(name, levels) {
    const row = document.getElementById("dungeonRow").content.firstElementChild.cloneNode(true);
    const input = row.querySelector('input[type="text"]');
    input.value = name;
    for (const level of row.querySelectorAll('input[type="checkbox"]')) level.checked = levels.includes(level.value);
    row.querySelector("button").onclick = () => {
      row.remove();
      selection();
    };
    rows.append(row);
    return input;
  }

  if (!targets.length) addRow("炎狱王座", []);
  for (const [name, levels] of dungeonGroups(targets)) addRow(name, levels);
  rows.oninput = selection;
  add.onclick = () => {
    const input = addRow("", []);
    selection();
    input.focus();
  };
  document.getElementById("dungeonCancel").onclick = () => dungeonDialog.close();
  save.onclick = () => {
    const result = selection();
    if (save.disabled) return;
    dungeonDialog.close();
    onConfirm({targets: result, claim_rewards: claim.checked});
  };
  selection();
  dungeonDialog.showModal();
}

// 另一窗口接管、设备离线或被移除时，不把旧选择提交到变化后的实例上。
function checkDungeonDialog() {
  const trigger = dungeonDialog.trigger;
  if (dungeonDialog.open && (!trigger.isConnected || trigger.matches(":disabled") || trigger.closest("[hidden]"))) {
    dungeonDialog.close();
  }
}
