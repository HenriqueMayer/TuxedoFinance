/* SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 */
/* The Sheet tab. The table and its Recalculate button work without this file;
   it adds spreadsheet keys, pasting and a preview of the totals. The preview
   never replaces an input, so focus and typed text stay in place. */
(() => {
    'use strict';
    if (window.TuxedoSheet) { window.TuxedoSheet.initialize(); return; }
    const DELAY = 350;

    function number(text) {
        const clean = String(text).trim().replace(/\s|R\$/g, '');
        if (!clean) return null;
        const comma = clean.lastIndexOf(','), dot = clean.lastIndexOf('.');
        const decimal = comma > dot ? ',' : '.';
        const value = comma >= 0 && dot >= 0 ? clean.split(decimal === ',' ? '.' : ',').join('').replace(decimal, '.') : clean.replace(',', '.');
        return Number(value);
    }

    function initialize(scope = document) {
        scope.querySelectorAll('[data-sheet]').forEach(form => {
            if (form.dataset.sheetReady) return;
            form.dataset.sheetReady = 'true';
            form.classList.add('sheet-live');
            const status = form.querySelector('[data-sheet-status]');
            const repeat = form.querySelector('[data-sheet-repeat]');
            const scroller = form.querySelector('[data-sheet-scroller]');
            const monthButtons = form.querySelector('[data-sheet-month-buttons]');
            const warnings = form.querySelector('[data-sheet-warnings]');
            let timer, controller, generation = 0, lastCell = null;
            if (repeat) repeat.hidden = false;
            if (monthButtons) monthButtons.hidden = false;

            const cells = () => Array.from(form.querySelectorAll('[data-sheet-cell]'));
            const rowCells = cell => Array.from(cell.closest('tr').querySelectorAll('[data-sheet-cell]'));

            function mark(cell) {
                const typed = number(cell.value), base = number(cell.dataset.base);
                const changed = typed !== null && typed !== (base === null ? 0 : base);
                cell.closest('td').classList.toggle('is-changed', changed);
            }

            function setStatus(text) { if (status) status.textContent = text; }

            function renderMessages(data) {
                let box = form.querySelector('[data-sheet-errors]');
                if (box) box.remove();
                if (data.errors && data.errors.length) {
                    box = document.createElement('section');
                    box.className = 'surface-panel space-y-1';
                    box.setAttribute('role', 'alert');
                    box.dataset.sheetErrors = '';
                    data.errors.forEach(message => {
                        const line = document.createElement('p');
                        line.className = 'text-expense dark:text-expense-light';
                        line.textContent = message;
                        box.append(line);
                    });
                    form.querySelector('[data-sheet-messages]').prepend(box);
                }
                if (warnings) {
                    warnings.replaceChildren(...(data.warnings || []).map(message => {
                        const line = document.createElement('p');
                        line.className = 'sheet-warning';
                        line.dataset.sheetWarning = '';
                        line.textContent = message;
                        return line;
                    }));
                }
            }

            function applyClt(data) {
                Object.entries(data.clt || {}).forEach(([key, row]) => {
                    Object.entries(row.cells).forEach(([name, cell]) => {
                        const input = form.elements.namedItem(name);
                        if (!input) return;
                        const followsBase = input.value === input.dataset.base || input.value === '';
                        input.dataset.base = cell.base;
                        if (followsBase && input !== document.activeElement) input.value = cell.base;
                        mark(input);
                    });
                    const panel = Array.from(form.querySelectorAll('[data-sheet-clt]')).find(item => item.dataset.sheetClt === key);
                    const result = panel && panel.querySelector('[data-sheet-clt-result]');
                    if (result && row.net) result.textContent = `${form.dataset.netLabel} ${row.net} · INSS ${row.inss} · IRRF ${row.irrf}`;
                });
            }

            function apply(data) {
                (data.totals || []).forEach(total => {
                    ['opening', 'income', 'expense', 'closing'].forEach(name => {
                        const target = form.querySelector(`[data-total="${name}"][data-month="${total.month}"]`);
                        if (!target) return;
                        target.textContent = total[name];
                        if (name === 'closing') target.classList.toggle('is-negative', total.negative);
                    });
                });
                applyClt(data);
                const bases = form.querySelector('[data-sheet-bases]');
                if (bases && data.bases) bases.value = JSON.stringify(data.bases);
                renderMessages(data);
            }

            async function preview() {
                const current = ++generation;
                if (controller) controller.abort();
                controller = new AbortController();
                setStatus(form.dataset.loadingLabel);
                try {
                    const response = await fetch(form.getAttribute('action'), {
                        method: 'POST', body: new FormData(form), signal: controller.signal,
                        credentials: 'same-origin', headers: { 'X-Sheet-Preview': '1', 'X-Requested-With': 'XMLHttpRequest' },
                    });
                    if (!response.ok) throw new Error(String(response.status));
                    const data = await response.json();
                    if (current !== generation) return;
                    apply(data);
                    setStatus('');
                    form.classList.add('sheet-live');
                } catch (error) {
                    if (error.name === 'AbortError' || current !== generation) return;
                    setStatus(form.dataset.errorLabel);
                    form.classList.remove('sheet-live');
                }
            }

            function schedule() { clearTimeout(timer); timer = setTimeout(preview, DELAY); }

            function move(cell, rowStep, columnStep) {
                let target = null;
                if (columnStep) {
                    const row = rowCells(cell);
                    target = row[row.indexOf(cell) + columnStep] || null;
                } else {
                    const all = cells();
                    const column = cell.closest('td').cellIndex;
                    let index = all.indexOf(cell) + rowStep;
                    while (index >= 0 && index < all.length) {
                        if (all[index].closest('td').cellIndex === column) { target = all[index]; break; }
                        index += rowStep;
                    }
                }
                if (target) { target.focus(); target.select(); }
            }

            function atEdge(cell, end) {
                if (cell.selectionStart !== cell.selectionEnd) return false;
                return end ? cell.selectionEnd === cell.value.length : cell.selectionStart === 0;
            }

            form.addEventListener('focusin', event => {
                if (!event.target.matches('[data-sheet-cell]')) return;
                lastCell = event.target;
                event.target.select();
            });

            form.addEventListener('input', event => {
                if (event.target.matches('[data-sheet-cell]')) mark(event.target);
                if (event.target.name && event.target.name !== 'name') schedule();
            });

            form.addEventListener('keydown', event => {
                const cell = event.target;
                if (!cell.matches('[data-sheet-cell]') || event.isComposing || event.ctrlKey || event.metaKey || event.altKey) return;
                if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
                    event.preventDefault();
                    move(cell, event.key === 'ArrowUp' ? -1 : 1, 0);
                } else if (event.key === 'Enter') {
                    event.preventDefault();
                    move(cell, event.shiftKey ? -1 : 1, 0);
                } else if (event.key === 'ArrowLeft' && atEdge(cell, false)) {
                    event.preventDefault();
                    move(cell, 0, -1);
                } else if (event.key === 'ArrowRight' && atEdge(cell, true)) {
                    event.preventDefault();
                    move(cell, 0, 1);
                } else if (event.key === 'Escape') {
                    cell.value = cell.dataset.base;
                    mark(cell);
                    schedule();
                }
            });

            form.addEventListener('paste', event => {
                const cell = event.target;
                if (!cell.matches('[data-sheet-cell]')) return;
                const text = (event.clipboardData || window.clipboardData).getData('text');
                if (!/[\t\r\n]/.test(text.trim())) return;
                event.preventDefault();
                const all = cells();
                const column = cell.closest('td').cellIndex;
                const rows = [];
                all.forEach(item => { const tr = item.closest('tr'); if (!rows.includes(tr)) rows.push(tr); });
                text.replace(/\r/g, '').replace(/\n$/, '').split('\n').forEach((line, rowOffset) => {
                    const tr = rows[rows.indexOf(cell.closest('tr')) + rowOffset];
                    if (!tr) return;
                    line.split('\t').forEach((value, columnOffset) => {
                        const target = tr.cells[column + columnOffset] && tr.cells[column + columnOffset].querySelector('[data-sheet-cell]');
                        if (target) { target.value = value.trim(); mark(target); }
                    });
                });
                schedule();
            });

            if (repeat) repeat.addEventListener('click', () => {
                if (!lastCell) return;
                const row = rowCells(lastCell);
                row.slice(row.indexOf(lastCell) + 1).forEach(item => { item.value = lastCell.value; mark(item); });
                schedule();
                lastCell.focus();
            });

            form.querySelectorAll('[data-sheet-scroll]').forEach(button => button.addEventListener('click', () => {
                const column = form.querySelector('.sheet-table thead th:nth-child(2)');
                scroller.scrollBy({ left: Number(button.dataset.sheetScroll) * column.offsetWidth, behavior: 'smooth' });
            }));

            // A Save or row action must not race a running preview.
            form.addEventListener('submit', () => { clearTimeout(timer); generation += 1; if (controller) controller.abort(); });
        });
    }

    window.TuxedoSheet = { initialize };
    initialize();
    document.addEventListener('htmx:load', event => initialize(event.target));
})();
