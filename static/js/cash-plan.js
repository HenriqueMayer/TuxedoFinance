/* SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 */
(() => {
    'use strict';
    if (window.TuxedoCashPlan) { window.TuxedoCashPlan.initialize(); return; }
    function initialize(scope = document) {
        scope.querySelectorAll('[data-cash-plan]').forEach(form => {
            if (form.dataset.cashReady) return;
            form.dataset.cashReady = 'true';
            const results = form.querySelector('#cash-results');
            const status = form.querySelector('#cash-preview-status');
            let timer, controller, generation = 0, recordsChanged = false;
            form.toggleAttribute('data-cash-invalid', Boolean(results.querySelector('[data-cash-invalid]')));
            function targetKeys(root) {
                return Array.from(root.querySelectorAll('[data-cash-target]'), item => item.dataset.cashTarget).join(',');
            }
            function applyTargets(html) {
                // Replace the monthly spending fields only when the months changed
                // and the person is not typing in them. Values come back bound.
                const targets = form.querySelector('#cash-target-fields');
                if (!targets || !html || targets.contains(document.activeElement)) return;
                const next = document.createElement('template');
                next.innerHTML = html;
                if (targetKeys(next.content) !== targetKeys(targets)) targets.innerHTML = html;
            }
            function applyCapture(data) {
                // Next months captures again on every request (D4-08). The form
                // keeps the fingerprint of the capture that the person last saw,
                // so Save can find a change that happened after it.
                const field = form.elements.namedItem('fingerprint');
                if (field && data.fingerprint) {
                    const changed = field.value && field.value !== data.fingerprint;
                    field.value = data.fingerprint;
                    form.dataset.sourceFingerprint = data.fingerprint;
                    if (changed) recordsChanged = true;
                }
                if (data.summary_html !== undefined) {
                    const summary = form.querySelector('#whatif-summary');
                    if (summary) summary.innerHTML = data.summary_html;
                }
                if (data.count_html !== undefined) {
                    const count = form.querySelector('[data-whatif-count]');
                    if (count) count.innerHTML = data.count_html;
                }
                applyTargets(data.targets_html);
                // The old cash workspace sends a signed capture reference instead.
                // A new plan without hypotheses may be recaptured for a changed
                // period. Only evidence and the still-empty month fields change.
                if (!data.snapshot) return;
                form.elements.namedItem('snapshot').value = data.snapshot;
                form.dataset.sourceFingerprint = data.fingerprint || '';
                const info = form.querySelector('#cash-source-info');
                if (info && data.sources_html) info.innerHTML = data.sources_html;
                const targets = form.querySelector('#cash-target-fields');
                if (targets && data.targets_html && !targets.contains(document.activeElement)) targets.innerHTML = data.targets_html;
            }
            async function calculate() {
                // A blur can queue a preview just before navigation removes
                // this form. Its timer must not submit an abandoned workspace.
                if (!form.isConnected) return;
                const current = ++generation;
                controller?.abort();
                controller = new AbortController();
                const payload = new FormData(form);
                payload.set('action', 'calculate');
                status.textContent = form.dataset.loadingLabel;
                try {
                    const response = await fetch(form.getAttribute('action') || location.href, { method:'POST', body:payload, credentials:'same-origin', signal:controller.signal,
                        headers:{'X-Cash-Preview':'1', 'X-Requested-With':'XMLHttpRequest'} });
                    if (current !== generation || !form.isConnected) return;
                    if (response.redirected || response.status === 401 || response.status === 403) {
                        // Authentication transitions restore a fresh document by
                        // GET, including its shell assets; never replay this POST.
                        location.assign(form.getAttribute('action') || location.href);
                        return;
                    }
                    if (!response.headers.get('content-type')?.includes('application/json')) throw new Error('Unavailable result');
                    const data = await response.json();
                    if (data.reauthorize) { location.assign(form.getAttribute('action') || location.href); return; }
                    if (current !== generation || !form.isConnected) return;
                    if (!data.html) throw new Error('Unavailable result');
                    const opened = new Set(Array.from(results.querySelectorAll('details[open][id]'), item => item.id));
                    const scrolls = Array.from(results.querySelectorAll('.cash-table-scroll'), item => [item.scrollLeft,item.scrollTop]);
                    const page = [window.scrollX, window.scrollY];
                    const focusId = results.contains(document.activeElement) ? document.activeElement.id : '';
                    form.toggleAttribute('data-cash-invalid', !data.valid);
                    // Only this output region changes. Inputs, selection, focus and
                    // all assumption disclosures remain mounted throughout.
                    // Help inside the replaced region closes with its owner; help
                    // elsewhere stays open. New help triggers are initialized.
                    if (results.querySelector('[data-help-trigger][aria-expanded="true"]')) window.TuxedoHelp?.close();
                    results.innerHTML = data.html;
                    window.TuxedoHelp?.init();
                    results.querySelectorAll('details[id]').forEach(item => { item.open = opened.has(item.id); });
                    results.querySelectorAll('.cash-table-scroll').forEach((item,index) => { if (scrolls[index]) item.scrollTo(...scrolls[index]); });
                    applyCapture(data);
                    if (focusId) results.querySelector(`[id="${CSS.escape(focusId)}"]`)?.focus({preventScroll:true});
                    window.scrollTo(...page);
                    results.toggleAttribute('data-cash-stale', !data.valid);
                    status.textContent = !data.valid ? form.dataset.staleLabel
                        : recordsChanged ? (form.dataset.recordsChangedLabel || '') : '';
                    recordsChanged = false;
                } catch (error) {
                    if (error.name !== 'AbortError' && current === generation) status.textContent = form.dataset.errorLabel;
                }
            }
            function edited(event) {
                if (event.target.closest('#cash-results') || event.target.name === 'name') return;
                clearTimeout(timer);
                // Invalidate even before the debounce; a late previous response
                // must never label the newer unfinished input as calculated.
                generation += 1;
                controller?.abort();
                results.setAttribute('data-cash-stale', '');
                status.textContent = form.dataset.staleLabel;
                timer = setTimeout(calculate, 350);
            }
            form.addEventListener('tuxedo:restore', () => {
                clearTimeout(timer); generation += 1; controller?.abort();
                results.setAttribute('data-cash-stale', '');
                status.textContent = form.dataset.cashSourceChanged ? form.dataset.sourceChangedLabel : form.dataset.staleLabel;
            });
            form.addEventListener('input', edited);
            form.addEventListener('change', edited);
            form.addEventListener('submit', event => {
                clearTimeout(timer); generation += 1; controller?.abort();
                if (event.submitter?.value === 'calculate') { event.preventDefault(); calculate(); }
            });
        });
    }
    function revisionOf(form) {
        // Saved scenarios carry their revision (D4-24); the old workspace a version.
        return form.elements.namedItem('revision')?.value || form.elements.namedItem('version')?.value || '';
    }
    function capture(root = document) {
        return Array.from(root.querySelectorAll('[data-cash-plan]'), form => ({formId:form.id,
            fingerprint:form.dataset.sourceFingerprint, version:revisionOf(form),
            counts:Object.fromEntries(['incomes','expenses','reserves'].map(prefix =>
                [prefix, form.querySelectorAll(`[data-cash-rows="${prefix}"] > [data-cash-row]`).length]))}));
    }
    function restore(snapshots, root = document) {
        const blocked = [];
        for (const snapshot of Array.isArray(snapshots) ? snapshots : []) {
            if (!snapshot || typeof snapshot.formId !== 'string') continue;
            const form = root.querySelector(`[data-cash-plan][id="${CSS.escape(snapshot.formId)}"]`);
            if (!form) continue;
            if (snapshot.fingerprint !== form.dataset.sourceFingerprint || snapshot.version !== revisionOf(form)) {
                form.dataset.cashSourceChanged = 'true';
                form.querySelector('#cash-results')?.setAttribute('data-cash-stale', '');
                const status = form.querySelector('#cash-preview-status');
                if (status) status.textContent = form.dataset.sourceChangedLabel;
                blocked.push(form.id);
                continue;
            }
            for (const prefix of ['incomes','expenses','reserves']) {
                const container = form.querySelector(`[data-cash-rows="${prefix}"]`);
                const template = form.querySelector(`[data-cash-row-template="${prefix}"]`);
                const count = Math.min(20, Math.max(1, Number(snapshot.counts?.[prefix]) || 1));
                if (!container || !template) continue;
                while (container.children.length > count) container.lastElementChild.remove();
                while (container.children.length < count) {
                    const index = container.children.length;
                    const copy = document.createElement('template');
                    // Only server-owned form markup is cloned; snapshots store
                    // row counts and values, never HTML or signed financial data.
                    copy.innerHTML = template.innerHTML.replaceAll('__prefix__', String(index)).replaceAll('__number__', String(index+1));
                    container.append(copy.content.cloneNode(true));
                }
                form.elements.namedItem(`${prefix}-TOTAL_FORMS`).value = String(count);
                const initial = form.elements.namedItem(`${prefix}-INITIAL_FORMS`);
                initial.value = String(Math.min(Number(initial.value)||0,count));
            }
        }
        return blocked;
    }
    window.TuxedoCashPlan = {initialize, capture, restore};
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => initialize()); else initialize();
    document.addEventListener('htmx:load', () => initialize());
})();
