// Сквозная проверка панели на тестовой базе: вход, показатели, поиск с фильтром, карточка записи, «Готово» и «Вернуть»,
// «Проекты», «База» и «Граф».
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "../../..");
const out = await mkdtemp(join(tmpdir(), "brain-app-test-"));
const server = spawn(process.env.PYTHON || "/usr/bin/python3", [join(root, "tests/app_fixture.py"), out],
  { cwd: root, stdio: ["ignore", "pipe", "inherit"] });
const firstLine = await new Promise((ok, fail) => {
  createInterface({ input: server.stdout }).once("line", ok);
  server.once("exit", (code) => fail(new Error(`сервер завершился с кодом ${code}`)));
});
const { url } = JSON.parse(firstLine);
const browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL || "chrome", headless: true });
const failures = [];

try {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  // Шрифты с Google Fonts не нужны: проверка не должна ходить в сеть.
  await ctx.route(/^https:\/\/fonts\./, (route) => route.fulfill({ contentType: "text/css", body: "" }));
  const page = await ctx.newPage();
  page.on("pageerror", (error) => failures.push(error.stack));
  // 409 сценарий вызывает сам (синхронизация «не установлена»): браузер пишет такой ответ в консоль как ошибку.
  page.on("console", (message) => {
    if (message.type() === "error" && !/status of 409/.test(message.text())) failures.push(message.text());
  });

  await page.goto(url);
  await page.locator("#stats").waitFor({ timeout: 5000 });
  assert.equal(new URL(page.url()).search, "", "токен убран из адреса после входа");
  assert.match(await page.locator("#stats").innerText(), /1\s+задача просрочена/);
  assert.match(await page.locator("#att-list").innerText(), /Выложить пост/);

  // Поиск: запись находится по названию, фильтр «Задачи» показывает задачу из карточки.
  await page.locator("#q").fill("субтитры");
  await page.locator("#res [data-id]").first().waitFor();
  assert.match(await page.locator("#res").innerText(), /Субтитры для рилса/);
  await page.locator('[data-f="type"][data-v="todo"]').click();
  await page.locator("#res .ty", { hasText: "задача" }).waitFor();
  assert.match(await page.locator("#res").innerText(), /Проверить шрифт на телефоне/);

  // Карточка записи открывается по Enter и закрывается по Esc.
  await page.locator("#q").press("Enter");
  await page.locator(".rp h2", { hasText: "Субтитры для рилса" }).waitFor();
  assert.match(page.url(), /#\?record=\d+$/);
  await page.keyboard.press("Escape");
  await page.locator(".rp").waitFor({ state: "detached" });

  // «Готово» убирает задачу, «Вернуть» возвращает.
  await page.locator("#att-list [data-done]").first().click();
  await page.locator(".toast", { hasText: "Задача закрыта" }).waitFor();
  assert.doesNotMatch(await page.locator("#att-list").innerText(), /Выложить пост/);
  await page.locator(".toast button").click();
  await page.locator("#att-list", { hasText: "Выложить пост" }).waitFor();

  // «Проекты»: тема, «Готово» и «Вернуть», переименование и «Вернуть», отвязка папки и «Вернуть», запись и «Назад».
  const club = () => page.locator("h1").filter({ hasText: /^Клуб$/ });
  await page.locator(".lg-sidebar-menu-button", { hasText: "Проекты" }).click();
  await page.locator(".pcard", { hasText: "Клуб" }).click();
  await club().waitFor();
  assert.match(decodeURIComponent(page.url()), /#topic\/Клуб$/);
  await page.locator("#t-task [data-done]").first().click();
  await page.locator(".toast", { hasText: "Задача закрыта" }).waitFor();
  assert.doesNotMatch(await page.locator("#t-task").innerText(), /Выложить пост/);
  await page.locator(".toast button").click();
  await page.locator("#t-task", { hasText: "Выложить пост" }).waitFor();

  await page.locator(".thead .menu > button").click();
  await page.locator(".menu-pop button", { hasText: "Переименовать" }).click();
  await page.locator("#dname").fill("Клуб 2");
  await page.locator("#dname").press("Enter");
  await page.locator("h1", { hasText: "Клуб 2" }).waitFor();
  await page.locator(".toast", { hasText: "переименована" }).locator("button").click();
  await club().waitFor();

  await page.locator('[data-unlink="club-landing"]').click();
  await page.locator(".toast", { hasText: "отвязана" }).waitFor();
  assert.equal(await page.locator(".folder").count(), 0);
  await page.locator(".toast button").click();
  await page.locator(".folder", { hasText: "club-landing" }).waitFor();

  await page.locator(".rec").first().click();
  await page.locator(".rp h2", { hasText: "Субтитры для рилса" }).waitFor();
  await page.goBack();
  await page.locator(".rp").waitFor({ state: "detached" });
  await club().waitFor();

  // «База»: тип знания и слово в адресе, карточка записи и «Назад», синхронизация (ответ сервера подменён).
  await page.locator(".lg-sidebar-menu-button", { hasText: "База" }).click();
  await page.locator("#feed .rcard").first().waitFor();
  await page.locator('[data-type="todo"]').click();
  await page.locator(".bcount", { hasText: "1 запись" }).waitFor();
  assert.match(await page.locator("#feed").innerText(), /Проверить шрифт на телефоне/);
  await page.locator("#bq").fill("субтитры");
  await page.waitForURL(/q=/);
  await page.locator(".bcount", { hasText: "1 запись" }).waitFor();
  await page.locator("#feed .rhead").first().click();
  await page.locator(".rp h2", { hasText: "Субтитры для рилса" }).waitFor();
  await page.goBack();
  await page.locator(".rp").waitFor({ state: "detached" });
  assert.match(decodeURIComponent(page.url()), /#base\?q=субтитры&type=todo$/);
  await page.route("**/api/sync", (route) => route.fulfill({
    status: 409, contentType: "application/json",
    body: JSON.stringify({ error: "Синхронизация по расписанию не установлена. Запусти в терминале: brain sync" }),
  }));
  await page.locator("#syncbtn").click();
  await page.locator(".toast", { hasText: "не установлена" }).waitFor();
  assert.equal(await page.locator("#syncbtn").isEnabled(), true);

  // «Граф»: карта, тема из поиска раскрывает записи, запись и «Назад», карточка, «Все записи», фильтр источника.
  // Узлы выбираются поиском: клик по точке холста в браузере без экрана ненадёжен.
  await page.locator(".lg-sidebar-menu-button", { hasText: "Граф" }).click();
  await page.locator(".gcanvas canvas").waitFor();
  await page.locator("#gstat", { hasText: "1 тема" }).waitFor();
  assert.match(await page.locator("#gstat").innerText(), /1 группа без темы/);
  await page.locator("#gq").fill("клуб");
  await page.locator("#gq").press("Enter");
  await page.locator(".gpanel h2", { hasText: /^Клуб$/ }).waitFor();
  assert.match(decodeURIComponent(page.url()), /#graph\?node=t:Клуб$/);
  await page.locator("#gstat", { hasText: "раскрыто 2 записи" }).waitFor();
  await page.locator(".gpanel .glist button", { hasText: "Субтитры для рилса" }).click();
  await page.locator(".gpanel h2", { hasText: "Субтитры для рилса" }).waitFor();
  await page.locator(".gpanel .gsum", { hasText: "Собрали рилс" }).waitFor();
  await page.goBack();
  await page.locator(".gpanel h2", { hasText: /^Клуб$/ }).waitFor();
  await page.goForward();
  await page.locator(".gpanel button", { hasText: "Открыть карточку" }).click();
  await page.locator(".rp h2", { hasText: "Субтитры для рилса" }).waitFor();
  await page.keyboard.press("Escape");
  await page.locator(".rp").waitFor({ state: "detached" });
  await page.locator(".gpanel h2", { hasText: "Субтитры для рилса" }).waitFor();
  await page.locator(".gbar .gseg [role=radio]", { hasText: "Все записи" }).click();
  await page.locator("#gstat", { hasText: "3 записи" }).waitFor();
  await page.locator("#gfbtn").click();
  await page.locator(".gpop label", { hasText: "Gmail" }).click();
  await page.locator("#gstat", { hasText: "2 записи" }).waitFor();
  assert.match(page.url(), /mode=all/);
  assert.match(page.url(), /off=gmail/);

  // Без WebGL граф не рисуется: вместо него — объяснение.
  const nogl = await ctx.newPage();
  await nogl.addInitScript(() => {
    const original = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (kind, ...args) {
      return String(kind).startsWith("webgl") ? null : original.call(this, kind, ...args);
    };
  });
  await nogl.goto(new URL(url).origin + "/#graph");
  await nogl.locator(".gmsg h2", { hasText: "3D недоступен в этом браузере" }).waitFor();
  await nogl.close();

  // Телефон: без горизонтальной прокрутки — на «Графе» и в «Базе».
  await page.setViewportSize({ width: 375, height: 812 });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 375);
  // На узком экране сайдбар спрятан: сначала открыть его кнопкой.
  await page.locator(".lg-sidebar-trigger").first().click();
  await page.locator(".lg-sidebar-menu-button", { hasText: "База" }).click();
  await page.locator("#feed .rcard").first().waitFor();
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 375);

  assert.deepEqual(failures, []);
  console.log("ok");
} finally {
  await browser.close();
  server.kill();
  await rm(out, { recursive: true, force: true });
}
