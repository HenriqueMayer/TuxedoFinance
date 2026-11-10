/* SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 */
/* Quick add of the transaction list. Without this file the form posts natively.
   With it, Save stays on the list: the server answers a new form and the
   results refresh. Private HTML is read once and never enters a history cache. */
(() => {
    'use strict';
    if (window.TuxedoQuickTransaction) { window.TuxedoQuickTransaction.initialize(); return; }
    const COMPACT = '(max-width: 639px)';

    function loaded(node) {
        if (window.htmx) window.htmx.process(node);
        node.dispatchEvent(new CustomEvent('htmx:load', {bubbles: true, detail: {elt: node}}));
    }

    async function refreshResults() {
        const response = await fetch(window.location.href, {credentials: 'same-origin'});
        if (!response.ok) return;
        const page = new DOMParser().parseFromString(await response.text(), 'text/html');
        ['transaction-filter-status', 'transaction-results'].forEach(id => {
            const fresh = page.getElementById(id), current = document.getElementById(id);
            if (!fresh || !current) return;
            current.replaceWith(fresh);
            loaded(fresh);
        });
    }

    function applyType(form) {
        const type = form.querySelector('input[name="transaction_type"]:checked')?.value || '';
        const category = form.elements.namedItem('category');
        const instrument = form.elements.namedItem('instrument');
        if (category) Array.from(category.options).forEach(option => {
            option.hidden = Boolean(option.dataset.transactionType && option.dataset.transactionType !== type);
            if (option.hidden && option.selected) category.value = '';
        });
        if (instrument) Array.from(instrument.options).forEach(option => {
            option.hidden = type === 'INCOME' && Boolean(option.value) && !option.dataset.income;
            if (option.hidden && option.selected) instrument.value = '';
        });
    }

    function initialize(scope = document) {
        scope.querySelectorAll('[data-quick-add]').forEach(panel => {
            if (panel.dataset.quickReady) return;
            panel.dataset.quickReady = 'true';
            const form = panel.querySelector('[data-quick-form]');
            const invalid = form.querySelector('[aria-invalid="true"], [role="alert"]');
            const saved = form.querySelector('[data-quick-saved]');
            if (window.matchMedia(COMPACT).matches && !invalid && !saved) panel.open = false;
            applyType(form);
            form.addEventListener('change', event => {
                if (event.target.name === 'transaction_type') applyType(form);
            });
            form.addEventListener('submit', async event => {
                if (event.submitter?.hasAttribute('data-quick-more') || form.dataset.quickBusy) return;
                event.preventDefault();
                form.dataset.quickBusy = 'true';
                try {
                    const response = await fetch(form.getAttribute('action'), {
                        method: 'POST', body: new FormData(form), credentials: 'same-origin',
                        headers: {'X-Quick-Add': '1', 'X-Requested-With': 'XMLHttpRequest'},
                    });
                    if (!response.ok) throw new Error(String(response.status));
                    const template = document.createElement('template');
                    template.innerHTML = await response.text();
                    const next = template.content.firstElementChild;
                    panel.replaceWith(next);
                    loaded(next);
                    initialize(next.parentElement);
                    const problem = next.querySelector('[aria-invalid="true"]');
                    (problem || next.querySelector('input[name="title"]')).focus();
                    if (next.querySelector('[data-quick-saved]')) await refreshResults();
                } catch (error) {
                    delete form.dataset.quickBusy;
                    form.submit();
                }
            });
        });
    }

    // Escape closes the editor of one row, like its Cancel link.
    document.addEventListener('keydown', event => {
        if (event.key !== 'Escape' || event.defaultPrevented) return;
        const cancel = event.target.closest?.('[data-row-edit]')?.querySelector('[data-row-cancel]');
        if (cancel) { event.preventDefault(); cancel.click(); }
    });

    window.TuxedoQuickTransaction = {initialize};
    initialize();
    document.addEventListener('htmx:load', event => initialize(event.target));
})();
