/* Only an isolated Django test installation. Never point at a real portal. */
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const base = process.env.COTA_CATALOGUE_TEST_URL;
const username = process.env.COTA_CATALOGUE_TEST_USER;
const password = process.env.COTA_CATALOGUE_TEST_PASSWORD;
assert(base && username && password);
assert(["localhost","127.0.0.1"].includes(new URL(base).hostname), "Local test instance only");
const keys = ["sonar_passive","sonar_active","periscope_optical","mast_optronic","radar",
              "radio_mast","radio_buoy","navigation_chart","navigation_instruments","safety_monitoring"];
(async () => {
    const options = {args:["--no-sandbox","--disable-dev-shm-usage"]};
    if (process.env.CHROMIUM_PATH) options.executablePath=process.env.CHROMIUM_PATH;
    if (process.env.COTA_CHROMIUM_MODULE) {
        const bundled = (await import(process.env.COTA_CHROMIUM_MODULE)).default;
        options.executablePath = await bundled.executablePath();
        options.args = bundled.args;
    }
    const browser = await chromium.launch(options);
    try {
        const page = await browser.newPage({viewport:{width:1440,height:900}});
        const errors = [];
        page.on("pageerror", e => errors.push(String(e)));
        await page.goto(base+"/login/");
        await page.locator("#id_username").fill(username);
        await page.locator("#id_password").fill(password);
        await page.locator('button[type="submit"]').click();
        await page.goto(base+"/catalogo-submarinos/nuevo/");
        await page.locator("#id_codigo").fill("SIS-"+Date.now());
        await page.locator("#id_familia").selectOption("DE");
        await page.locator("#id_nombre").fill("Ensayo ficticio de sistemas");
        await page.getByRole("button",{name:"Crear borrador"}).click();
        await page.waitForURL("**/v/1/");
        const panel = page.locator("#optional-systems");
        const mode = page.locator("#id_system_mode");
        assert.equal(await mode.inputValue(),"LEGACY");
        assert(await page.locator("#optional-systems-fields").isHidden());
        await mode.selectOption("DECLARED");
        assert(await page.locator("#optional-systems-fields").isVisible());
        for (const key of keys) {
            assert.equal(await page.locator("#id_system_"+key).inputValue(),"");
            await page.locator("#id_system_"+key).selectOption(
                key==="radar" || key==="radio_mast" ? "YES":"NO");
        }
        // Explicit omissions, not unchecked boxes mistaken for absence.
        await page.locator("#id_system_radar").selectOption("");
        await page.getByRole("button",{name:"Comprobar sin guardar"}).click();
        await panel.getByText("Indica si el equipo está instalado.").waitFor();
        assert.equal(await page.locator("#id_edicion").inputValue(),"1");
        await page.locator("#id_system_radar").selectOption("YES");
        await page.getByRole("button",{name:"Comprobar sin guardar"}).click();
        await panel.getByText("Borrador sin guardar", {exact:false}).waitFor();
        assert.equal(await page.locator("#id_edicion").inputValue(),"1");
        assert.equal(await mode.inputValue(),"DECLARED");
        const design=page.locator("#station-design");
        assert.equal(await design.locator('[data-group="sonar"]').getAttribute("data-state"),"ABSENT");
        assert.equal(await design.locator('[data-group="observation"]').getAttribute("data-state"),"UNIMPLEMENTED");
        assert.equal(await design.locator('[data-system="radio_mast"]').getAttribute("data-state"),"PLANNED");
        assert.equal(await design.locator('[data-group="communications"]').getAttribute("data-state"),"CORE");
        assert.equal(await design.locator("a").count(),0);
        assert.equal(await page.locator("#id_system_radar").inputValue(),"YES");
        if (process.env.COTA_SYSTEMS_SCREENSHOT) {
            await panel.screenshot({path:process.env.COTA_SYSTEMS_SCREENSHOT});
        }
        await page.setViewportSize({width:390,height:844});
        assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth+1));
        await page.setViewportSize({width:1440,height:900});
        await page.getByRole("button",{name:"Validar y guardar borrador"}).click();
        await page.waitForFunction(()=>document.querySelector("#id_edicion").value==="2");
        assert.equal(await page.getByRole("link",{name:"Publicar versión guardada"}).count(),1);
        await panel.getByText("Los equipos con interfaz implementada", {exact:false}).waitFor();
        assert.equal(await mode.locator("option").count(),1);
        await page.reload();
        assert.equal(await page.locator("#id_system_radar").inputValue(),"YES");
        assert.equal(await page.locator("#id_system_sonar_active").inputValue(),"NO");
        await page.locator("#id_system_radar").selectOption("NO");
        await page.getByRole("button",{name:"Validar y guardar borrador"}).click();
        await page.waitForFunction(()=>document.querySelector("#id_edicion").value==="3");
        assert.equal(await page.locator("#id_system_radar").inputValue(),"NO");
        await page.getByRole("link",{name:"Publicar versión guardada"}).click();
        await page.locator("#id_confirmar").check();
        await page.getByRole("button",{name:"Confirmar",exact:true}).click();
        await page.getByText("Versión publicada (solo lectura)",{exact:false}).waitFor();
        assert.equal(await page.locator("#id_system_mode").count(),0);
        const download = page.getByRole("link",{name:"Descargar JSON"});
        const response = await page.request.get(new URL(await download.getAttribute("href"),base).href);
        assert.equal(response.status(),200);
        const doc=await response.json();
        assert.equal(doc.schema_version,4);
        assert.equal(doc.parameters.installed_systems.radio_mast,true);
        assert.equal(doc.parameters.installed_systems.radar,false);
        assert.equal(errors.length,0,errors.join("\n"));
        console.log("Chromium: declaración explícita, validación, previsualización, móvil, guardado, reapertura, publicación y descarga correctos.");
    } finally { await browser.close(); }
})().catch(err=>{console.error(err);process.exitCode=1;});
