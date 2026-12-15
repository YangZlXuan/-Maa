"use strict";

// 单开和多开共用表单。每次打开只回填当前设备已保存的角色。
const roleDialog = document.createElement("dialog");
roleDialog.id = "roleDialog";
roleDialog.setAttribute("aria-labelledby", "roleHeading");
roleDialog.setAttribute("aria-describedby", "roleHelp");
roleDialog.innerHTML = `
  <h2 id="roleHeading"></h2>
  <p id="roleHelp">设备检测、大矿监视或空闲守候连续 3 次恢复失败后，助手会重启游戏并选择绑定角色。未绑定时不会自动重启。保存绑定不会立即切换角色。</p>
  <form id="roleForm">
    <label for="roleName">角色名</label>
    <input type="text" id="roleName" autocomplete="off" placeholder="请输入游戏中的完整角色名" required>
    <label for="roleServer">服务器</label>
    <input type="text" id="roleServer" autocomplete="off" placeholder="请输入角色所在的完整服务器名" required>
    <p id="roleError" role="alert" hidden></p>
    <div class="role-actions">
      <button type="button" id="roleUnbind">解除绑定</button>
      <button type="button" id="roleCancel">取消</button>
      <button type="submit" id="roleSave">保存绑定</button>
    </div>
  </form>`;
document.body.append(roleDialog);

function renderRole(button, state, locked) {
  button.hidden = !state;
  button.disabled = !state || locked;
  const role = state?.role;
  button.querySelector("span").textContent = role ? `已绑定 · ${role.name} · ${role.server}` : "未绑定角色 · 不自动重启";
  button.querySelector("b").textContent = role ? "修改绑定" : "绑定角色";
}

function checkRoleDialog() {
  const trigger = roleDialog.trigger;
  if (roleDialog.open && (!trigger.isConnected || trigger.disabled)) roleDialog.close();
}

function chooseRole(trigger, state, index) {
  const {device, role} = state;
  const multi = index !== undefined;
  const form = document.getElementById("roleForm");
  const name = document.getElementById("roleName");
  const server = document.getElementById("roleServer");
  const save = document.getElementById("roleSave");
  const unbind = document.getElementById("roleUnbind");
  const cancel = document.getElementById("roleCancel");
  const error = document.getElementById("roleError");
  document.getElementById("roleHeading").textContent = `MuMu ${index ?? state.instance} · 角色绑定`;
  roleDialog.trigger = trigger;
  name.value = role?.name ?? "";
  server.value = role?.server ?? "";
  unbind.hidden = !role;
  let pending = false;

  function update() {
    save.disabled = pending || !name.value.trim() || !server.value.trim();
    unbind.disabled = cancel.disabled = name.disabled = server.disabled = pending;
  }

  async function submit(target) {
    if (pending || trigger.disabled || !trigger.isConnected) return;
    pending = true;
    error.hidden = true;
    update();
    try {
      const data = {role: target};
      const headers = {"Content-Type": "application/json"};
      if (!multi) headers["X-MuMu-Device"] = device;
      const response = await fetch(multi ? `/api/${index}/role` : "/api/role", {
        method: "POST", headers, body: JSON.stringify(multi ? {device, data} : data)
      });
      const result = await response.json();
      if (!response.ok || !result.ok) throw new Error(result.error || "未确认角色绑定，请检查设备状态。");
      roleDialog.close();
      await refresh();
    } catch (err) {
      error.textContent = "角色绑定未确认。" + err.message;
      error.hidden = false;
    } finally {
      pending = false;
      update();
    }
  }

  form.oninput = update;
  form.onsubmit = event => {
    event.preventDefault();
    if (!save.disabled) submit({name: name.value.trim(), server: server.value.trim()});
  };
  unbind.onclick = () => submit(null);
  cancel.onclick = () => roleDialog.close();
  roleDialog.oncancel = event => { if (pending) event.preventDefault(); };
  error.hidden = true;
  update();
  roleDialog.showModal();
}
