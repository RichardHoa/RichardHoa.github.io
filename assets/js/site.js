"use strict";

// Loaded without defer so the saved preference applies before first paint, avoiding a flash of the wrong colors.
(() => {
    const COLOR_MODES = ["system", "light", "dark"];
    const root = document.documentElement;

    const read = (key) => {
        try {
            return localStorage.getItem(key);
        } catch {
            return null;
        }
    };
    const write = (key, value) => {
        try {
            localStorage.setItem(key, value);
        } catch {
            // Private browsing can block storage; the choice then lasts only for this page.
        }
    };

    const savedColorMode = read("color-mode");
    let colorMode = COLOR_MODES.includes(savedColorMode) ? savedColorMode : "system";

    const applyColorMode = () => {
        if (colorMode === "system") delete root.dataset.colorMode;
        else root.dataset.colorMode = colorMode;
    };
    applyColorMode();

    document.addEventListener("DOMContentLoaded", () => {
        const printButton = document.querySelector("[data-action=print]");
        if (printButton) {
            printButton.addEventListener("click", () => window.print());
            printButton.hidden = false;
        }

        const controls = document.querySelector(".site-controls");
        if (!controls) return;
        const colorModeButton = controls.querySelector("[data-action=color-mode]");

        const updateButton = () => {
            const label = colorMode[0].toUpperCase() + colorMode.slice(1);
            colorModeButton.textContent = `Colors: ${label}`;
        };
        colorModeButton.addEventListener("click", () => {
            colorMode = COLOR_MODES[(COLOR_MODES.indexOf(colorMode) + 1) % COLOR_MODES.length];
            write("color-mode", colorMode);
            applyColorMode();
            updateButton();
        });

        updateButton();
        controls.hidden = false;
    });
})();
