/* SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 */
/*
 * Streaming for the assistant composer (docs/v2/assistant.md, "Interface").
 *
 * The composer is a native POST form; this script only enhances it.
 * - Send posts the same form data with fetch and `Accept: text/event-stream`.
 *   The server answers Server-Sent Events: `start`, then `text`, `tool` and
 *   `usage`, then one terminal event, `done` or `error`.
 * - The page shows the question and the arriving text as plain text nodes. It
 *   never parses reply text as HTML. After the terminal event, the page reads
 *   the conversation again with an authorized GET and shows the reply that the
 *   server rendered and stored.
 * - A refused or invalid send answers HTML. The page shows that HTML, which
 *   keeps the typed question and the translated form error.
 * - Stop posts the stop form. The stream then ends with its terminal event.
 * - Ctrl+Enter (Command+Enter on macOS) in the question sends the form.
 * Delegated listeners survive HTMX body swaps; the script installs them once.
 */
(() => {
    'use strict';
    if (window.TuxedoAssistantChat) return;
    window.TuxedoAssistantChat = {version: 1};

    const root = () => document.querySelector('[data-assistant-root]');
    let active = null;

    function element(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    function format(template, values) {
        return template.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    }

    function draft(form, question) {
        // The draft shows the question and the arriving reply as text only.
        const thread = root().querySelector('[data-assistant-thread]');
        thread.hidden = false;
        root().querySelector('[data-assistant-empty]')?.remove();
        const asked = element('li', 'assistant-message assistant-message-question');
        asked.append(element('p', 'assistant-role', form.dataset.labelQuestion),
            element('div', 'assistant-text assistant-plain', question));
        const reply = element('li', 'assistant-message assistant-message-reply assistant-message-draft');
        reply.setAttribute('data-assistant-draft', '');
        const text = element('div', 'assistant-markdown assistant-plain');
        const body = document.createTextNode('');
        text.append(body);
        const consulted = element('p', 'assistant-meta');
        consulted.hidden = true;
        const tokens = element('p', 'assistant-meta');
        tokens.hidden = true;
        const note = element('p', 'assistant-note');
        note.hidden = true;
        reply.append(element('p', 'assistant-role', form.dataset.labelReply), text, consulted, tokens, note);
        thread.append(asked, reply);
        thread.setAttribute('aria-busy', 'true');
        reply.scrollIntoView({block: 'nearest'});
        return {body, consulted, tools: [], tokens, note, thread};
    }

    function setBusy(form, busy) {
        const question = form.querySelector('[data-assistant-question]');
        const send = form.querySelector('[data-assistant-send]');
        const stop = form.querySelector('[data-assistant-stop-button]');
        if (question) question.readOnly = busy;
        if (send) send.disabled = busy;
        if (stop) stop.hidden = !busy;
        form.toggleAttribute('data-assistant-busy', busy);
    }

    function status(form, text) {
        const node = form.querySelector('[data-assistant-status]');
        if (node) node.textContent = text;
    }

    function replaceRoot(html, focusQuestion) {
        // Replace only the assistant region with the server's authorized HTML.
        const next = new DOMParser().parseFromString(html, 'text/html');
        const fresh = next.querySelector('[data-assistant-root]');
        const current = root();
        const owner = next.querySelector('main')?.dataset.workspaceUser;
        if (!fresh || !current || owner !== document.querySelector('main')?.dataset.workspaceUser) return false;
        current.replaceWith(document.importNode(fresh, true));
        const summary = root().querySelector('[data-form-error-summary]');
        if (summary) summary.focus();
        else if (focusQuestion) root().querySelector('[data-assistant-question]')?.focus({preventScroll: true});
        // The new composer defaults are not an unsent draft.
        document.dispatchEvent(new CustomEvent('tuxedo:workspace-navigated'));
        return true;
    }

    async function reload(url, focusQuestion) {
        try {
            const response = await fetch(url, {credentials: 'same-origin', headers: {Accept: 'text/html'}});
            const target = new URL(response.url, location.href);
            if (response.ok && !response.redirected && target.pathname === location.pathname
                    && replaceRoot(await response.text(), focusQuestion)) {
                document.getElementById('assistant-latest')?.scrollIntoView({block: 'start'});
                return;
            }
        } catch (_) { /* Fall back to a native navigation below. */ }
        location.assign(url);
    }

    function handle(state, kind, data) {
        if (kind === 'start') {
            state.conversation = data.conversation;
            const stopForm = document.getElementById('assistant-stop-form');
            if (stopForm && data.conversation) stopForm.action = data.conversation + 'stop/';
        } else if (kind === 'text') {
            state.view.body.appendData(data.text || '');
        } else if (kind === 'tool') {
            const label = data.status_label ? `${data.label} (${data.status_label})` : data.label;
            state.view.tools.push(label);
            state.view.consulted.textContent = `${state.form.dataset.labelConsulting} ${state.view.tools.join(', ')}`;
            state.view.consulted.hidden = false;
        } else if (kind === 'usage' || kind === 'done') {
            if (data.input_tokens || data.output_tokens) {
                state.view.tokens.textContent = format(state.form.dataset.labelTokens,
                    {input: data.input_tokens || 0, output: data.output_tokens || 0});
                state.view.tokens.hidden = false;
            }
        }
        if (kind === 'done' || kind === 'error') {
            state.finished = true;
            if (data.note) { state.view.note.textContent = data.note; state.view.note.hidden = false; }
        }
    }

    async function read(state, response) {
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        for (;;) {
            const {value, done} = await reader.read();
            buffer += decoder.decode(value || new Uint8Array(), {stream: !done});
            let boundary;
            while ((boundary = buffer.indexOf('\n\n')) >= 0) {
                const block = buffer.slice(0, boundary);
                buffer = buffer.slice(boundary + 2);
                let kind = 'message';
                const data = [];
                block.split('\n').forEach(line => {
                    if (line.startsWith('event:')) kind = line.slice(6).trim();
                    else if (line.startsWith('data:')) data.push(line.slice(5).trim());
                });
                let parsed = {};
                try { parsed = JSON.parse(data.join('\n') || '{}'); } catch (_) { parsed = {}; }
                handle(state, kind, parsed);
            }
            if (done) return;
        }
    }

    async function send(form) {
        const question = form.querySelector('[data-assistant-question]');
        const text = question ? question.value : '';
        const focusQuestion = document.activeElement === question || form.contains(document.activeElement);
        const controller = new AbortController();
        const state = {form, controller, conversation: root().dataset.assistantConversation || '', finished: false};
        active = state;
        setBusy(form, true);
        status(form, form.dataset.statusAnswering);
        let response;
        try {
            response = await fetch(form.action, {
                method: 'POST', body: new FormData(form), credentials: 'same-origin', signal: controller.signal,
                headers: {Accept: 'text/event-stream'},
            });
        } catch (_) {
            active = null;
            setBusy(form, false);
            status(form, form.dataset.statusFailed);
            return;
        }
        const type = response.headers.get('Content-Type') || '';
        if (!type.startsWith('text/event-stream')) {
            // A refused or invalid send: show the server's form with its error.
            active = null;
            if (response.redirected) location.assign(response.url);
            else if (!replaceRoot(await response.text(), true)) HTMLFormElement.prototype.submit.call(form);
            return;
        }
        state.view = draft(form, text.trim());
        try {
            await read(state, response);
        } catch (_) { /* The terminal state is read from the server below. */ }
        active = null;
        state.view.thread.removeAttribute('aria-busy');
        if (!state.finished) status(form, form.dataset.statusFailed);
        else status(form, form.dataset.statusDone);
        if (!state.conversation) { setBusy(form, false); return; }
        if (root().dataset.assistantConversation === state.conversation) await reload(state.conversation, focusQuestion);
        else location.assign(state.conversation + '#assistant-latest');
    }

    async function stop(form) {
        const state = active;
        const composer = root()?.querySelector('[data-assistant-composer]');
        if (composer) status(composer, composer.dataset.statusStopping);
        try {
            await fetch(form.action, {method: 'POST', body: new FormData(form), credentials: 'same-origin',
                headers: {Accept: 'application/json'}});
        } catch (_) { /* The stream or the reload below reports the result. */ }
        // A stream that does not end soon after Stop is closed by the page;
        // closing the connection also ends the run on the server.
        if (state) setTimeout(() => { if (active === state && !state.finished) state.controller.abort(); }, 5000);
        else if (root()?.dataset.assistantConversation) reload(root().dataset.assistantConversation, false);
    }

    document.addEventListener('submit', event => {
        const form = event.target;
        if (!(form instanceof HTMLFormElement) || !window.fetch || !window.TextDecoder) return;
        if (form.matches('[data-assistant-composer]')) {
            event.preventDefault();
            if (!active) send(form);
        } else if (form.matches('[data-assistant-stop]') && form.action) {
            event.preventDefault();
            stop(form);
        }
    });

    document.addEventListener('keydown', event => {
        if (event.key !== 'Enter' || !(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey) return;
        const question = event.target.closest?.('[data-assistant-question]');
        const form = question?.form;
        if (!form || !form.matches('[data-assistant-composer]') || active) return;
        event.preventDefault();
        form.requestSubmit(form.querySelector('[data-assistant-send]'));
    });
})();
