"use strict";

// 已在运行的任务仍保留本轮早先的原始日志，单开和多开页面统一显示名称。
function foodLogText(message) {
  return message.replace("发现红花，", "发现火龙果，")
    .replace("发现冰块，", "发现冰冻海虾，")
    .replace("发现蓝花，", "发现冰晶果，")
    .replace("已采集汁火龙果 ×", "已采集多汁火龙果 ×");
}
