"use strict";

const total = document.getElementById("id_inventory_budget");
const capacities = ["torpedo_capacity", "cruise_capacity", "ballistic_capacity"]
    .map(name => document.getElementById("id_" + name));
if (total && capacities.every(Boolean)) {
    const update = () => {
        const values = capacities.map(field => Number(field.value));
        total.value = capacities.every((field, index) =>
            field.value.trim() !== "" && Number.isSafeInteger(values[index]) && values[index] >= 0
        ) ? String(values.reduce((sum, value) => sum + value, 0)) : "";
    };
    capacities.forEach(field => field.addEventListener("input", update));
    update();
}
