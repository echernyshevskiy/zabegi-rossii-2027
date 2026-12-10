# Saved public event cards

Captured on 10 December 2026 from the URLs in the adjacent route JSON files.
RussiaRunning and Limetime are complete transport responses from the bounded
stage-2 sample. The IRONSTAR sample is minimized as described below. The ProБЕГ
fixture contains only the event hero; contact and footer blocks are removed.
No participant lists or registration forms are used.

The parsers cross-check event identity, 2027 dates and place; tests also cover
synthetic negative variants. Aggregate minimum prices are never distributed over
courses. `PelmenGlazov` retains the real zero-length team entry to verify that it
does not become an invented 15 km course.

## Fixture hygiene

The IRONSTAR HTML sample retains the visible event card and JSON-LD used by
the parser. Runtime scripts and unrelated third-party frontend configuration
were removed during the security review on 2026-12-10. A copied public Google
Maps key triggered secret-scanning alert 1; its value is deliberately not recorded
here. reCAPTCHA site keys and Web Push public configuration are not server secrets,
but the offline sample does not need to preserve those values either.

Historical commits remain unchanged. Sanitizing the current sample neither
revokes a credential nor resolves a GitHub alert. Do not copy tokens, private keys,
session material or unrelated runtime configuration into future fixtures. Keep
the data required to reproduce parser behavior; remove unrelated configuration
before committing. The source-fixture test checks a limited set of provider
credential signatures without printing matching values. It does not replace
repository and history secret scanning.
