/* Run against an isolated Django test installation, never a production portal. */
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const base = process.env.COTA_CATALOGUE_TEST_URL;
const username = process.env.COTA_CATALOGUE_TEST_USER;
const password = process.env.COTA_CATALOGUE_TEST_PASSWORD;
assert(base && username && password, "Configure the isolated catalogue test URL and credentials");
assert(["localhost", "127.0.0.1"].includes(new URL(base).hostname), "Local test instance only");
(async () => {
    const options = {args: ["--no-sandbox", "--disable-dev-shm-usage"]};
    if (process.env.CHROMIUM_PATH) options.executablePath = process.env.CHROMIUM_PATH;
    if (process.env.COTA_CHROMIUM_MODULE) {
        const bundled = (await import(process.env.COTA_CHROMIUM_MODULE)).default;
        options.executablePath = await bundled.executablePath();
        options.args = bundled.args;
    }
    const browser = await chromium.launch(options);
    try {
        const page = await browser.newPage({viewport: {width: 1440, height: 900}});
        const errors = [];
        page.on("pageerror", e => errors.push(String(e)));
        await page.goto(base + "/login/");
        await page.locator("#id_username").fill(username);
        await page.locator("#id_password").fill(password);
        await page.locator('button[type="submit"]').click();
        await page.goto(base + "/catalogo-submarinos/nuevo/");
        const code = "COB-" + Date.now();
        await page.locator("#id_codigo").fill(code);
        await page.locator("#id_familia").selectOption("NUC");
        await page.locator("#id_nombre").fill("Banco de prueba ficticio");
        await page.getByRole("button", {name: "Crear borrador"}).click();
        await page.waitForURL("**/v/1/");
        const coverage = page.locator('section[aria-labelledby="coverage-title"]');
        assert((await coverage.textContent()).includes("Inferido por compatibilidad"));
        await page.locator("#id_reactor_count").fill("2");
        await page.locator("#id_motor_count").fill("2");
        await page.locator("#id_shaft_count").fill("2");
        await page.getByRole("button", {name: "Comprobar sin guardar"}).click();
        await page.getByRole("status").filter({hasText: "No se ha guardado"}).waitFor();
        assert((await coverage.textContent()).includes("Disponibilidad individual; recursos comunes"));
        assert((await coverage.getByRole("row").filter({hasText: "Reactores"}).textContent()).includes("2"));
        assert.equal(await page.locator("#id_edicion").inputValue(), "1");
        await page.setViewportSize({width: 390, height: 844});
        assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1));
        await page.setViewportSize({width: 1440, height: 900});
        await page.getByRole("button", {name: "Validar y guardar borrador"}).click();
        await page.waitForFunction(() => document.querySelector("#id_edicion").value === "2");
        assert((await coverage.textContent()).includes("Versión guardada"));
        await page.getByRole("link", {name: "Publicar versión guardada"}).click();
        await page.locator("#id_confirmar").check();
        await page.getByRole("button", {name: "Confirmar", exact: true}).click();
        await page.waitForURL("**/v/1/");
        assert(await page.getByText("Versión publicada (solo lectura)").isVisible());
        assert.equal(await page.getByRole("button", {name: "Comprobar sin guardar"}).count(), 0);
        assert.equal(errors.length, 0, errors.join("\n"));
        console.log("Chromium: validación, previsualización, móvil, guardado y publicación correctos.");
    } finally { await browser.close(); }
})().catch(err => {console.error(err); process.exitCode = 1;});
