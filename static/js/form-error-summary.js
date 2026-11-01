/* Focus the real editable control after following a server-rendered error link. */
(() => {
    if (window.TuxedoErrorSummary) return;
    window.TuxedoErrorSummary = true;
    document.addEventListener('click', event => {
        const link = event.target.closest('[data-form-error-summary] [data-error-field]');
        if (!link) return;
        const form = link.closest('form');
        const named = form?.elements.namedItem(link.dataset.errorField);
        let target = named instanceof RadioNodeList ? named[0] : named;
        if (!target) return;
        for (let parent = target.parentElement; parent; parent = parent.parentElement) {
            if (parent.tagName === 'DETAILS') parent.open = true;
        }
        if (target.tagName === 'SELECT' && target.hidden) {
            target = document.getElementById(target.dataset.searchId || `${target.id}-search`) || target;
        }
        if (target.disabled || target.hidden) return;
        event.preventDefault();
        target.focus();
        target.scrollIntoView({block: 'center', behavior: 'instant'});
    });
})();
