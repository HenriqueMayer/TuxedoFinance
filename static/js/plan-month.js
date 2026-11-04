/* SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 */
/* Month links of This month (docs/apps/planning.md#this-month).
 *
 * A month change is an ordinary GET link; without JavaScript it works the
 * same. The boosted swap replaces the page, so this script returns keyboard
 * focus to the activated control (previous, next or "Back to this month")
 * after the new month renders. An unavailable bound keeps the same ID with
 * tabindex -1, so focus stays in the rail. The focus request lives only in
 * this tab and is removed when it is used.
 */
(() => {
    'use strict';
    const KEY = 'tuxedo-plan-month-focus';
    if (window.TuxedoPlanMonth) { window.TuxedoPlanMonth.restore(); return; }

    function read() {
        try { return sessionStorage.getItem(KEY); } catch (error) { return null; }
    }
    function write(value) {
        try {
            if (value) sessionStorage.setItem(KEY, value);
            else sessionStorage.removeItem(KEY);
        } catch (error) { /* Storage can be blocked; focus then stays with the browser. */ }
    }
    function restore() {
        const id = read();
        if (!id) return;
        write(null);
        const target = document.getElementById(id) || document.getElementById('plan-month-heading');
        if (target && document.querySelector('[data-plan-month]')) target.focus({preventScroll: true});
    }
    document.addEventListener('click', event => {
        const link = event.target.closest('[data-plan-month-link]');
        // Only a plain activation navigates in this tab.
        if (!link || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey
            || event.shiftKey || event.altKey) return;
        write(link.id === 'plan-month-current' ? 'plan-month-heading' : link.id);
    });
    document.addEventListener('htmx:load', restore);
    window.TuxedoPlanMonth = {restore};
    restore();
})();
