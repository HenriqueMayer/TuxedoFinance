/* SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 */
/* Automatic, read-only financial-effect preview for non-obvious entries.
 *
 * Credit-card purchases, installment plans and monthly recurrences have an
 * effect that is not visible from the fields alone (billed month, due date,
 * repeated amounts). For these, the bound form is posted with the
 * X-Effect-Preview header; the server validates it and returns only the
 * effect section, never saving. Other entries keep the static explanation.
 * The native Review financial effect submit remains the no-JavaScript path.
 */
(() => {
    'use strict';
    const DELAY = 450;

    function initialize(scope = document) {
        scope.querySelectorAll('form[data-transaction-entry]').forEach(form => {
            if (form.dataset.effectPreviewReady) return;
            const region = form.querySelector('#financial-effect-region');
            if (!region) return;
            form.dataset.effectPreviewReady = 'true';
            const original = region.innerHTML;
            let timer, controller, generation = 0;

            function value(name) {
                const field = form.elements.namedItem(name);
                if (!field) return '';
                if (field instanceof RadioNodeList) return field.value;
                if (field.type === 'checkbox') return field.checked ? 'on' : '';
                return field.value;
            }

            function relevant() {
                return value('payment_channel') === 'CREDIT_CARD'
                    || Number(value('installments') || 1) > 1
                    || value('is_fixed') === 'on';
            }

            async function preview() {
                if (!form.isConnected) return;
                const current = ++generation;
                controller?.abort();
                controller = new AbortController();
                const body = new FormData(form);
                body.delete('save_another');
                body.delete('add_split');
                body.set('review_effect', '1');
                try {
                    const response = await fetch(form.getAttribute('action') || location.href, {
                        method: 'POST', body, credentials: 'same-origin', signal: controller.signal,
                        headers: {'X-Effect-Preview': '1', 'X-Requested-With': 'XMLHttpRequest'},
                    });
                    // A login redirect or failure keeps the current explanation;
                    // the explicit submit still validates on the server.
                    if (current !== generation || !form.isConnected || response.redirected || !response.ok) return;
                    const html = await response.text();
                    if (current === generation) region.innerHTML = html;
                } catch (error) {
                    if (error.name !== 'AbortError') region.innerHTML = original;
                }
            }

            function edited(event) {
                if (event.target.closest('#financial-effect-region')) return;
                clearTimeout(timer);
                generation += 1;
                controller?.abort();
                if (!relevant()) {
                    region.innerHTML = original;
                    return;
                }
                timer = setTimeout(preview, DELAY);
            }

            form.addEventListener('input', edited);
            form.addEventListener('change', edited);
            form.addEventListener('submit', () => {
                clearTimeout(timer);
                generation += 1;
                controller?.abort();
            });
            if (relevant()) timer = setTimeout(preview, 0);
        });
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => initialize());
    else initialize();
    document.addEventListener('htmx:load', () => initialize());
})();
