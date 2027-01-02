"use strict";

const systemMode = document.getElementById("id_system_mode");
const systemFields = document.getElementById("optional-systems-fields");

if (systemMode && systemFields) {
    const syncSystems = () => {
        const show = systemMode.value === "DECLARED";
        systemFields.hidden = !show;
        systemFields.style.display = show ? "" : "none";
        for (const field of systemFields.querySelectorAll("select")) {
            field.disabled = !show;
        }
    };
    systemMode.addEventListener("change", syncSystems);
    syncSystems();
}
