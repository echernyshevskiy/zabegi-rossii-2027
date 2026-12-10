# Public fee-reader fixtures

Captured on 10 December 2026. `rr-ID.source` is the public detailedEvent response; `rr-ID-prices.source` is the unmodified public getPersonalPrices batch containing its EventId. The public event UI formats Price and PricePeriods.Price as rubles; `/assets/index-DkWI5WJA.js` selects getPersonalPrices for individuals and getOrganizationPrices for companies. No login, user discount, cart or registration write is involved.

Source URLs and course-code bindings are in pilot/commercial_sources.json and are also derived from the approved catalogue's registration links. `myrace-80` is https://myrace.info/events/2234 (City Trail 1 Izmailovo); the exact configured title is checked in tests. `myrace-43` contains the real accommodation/residency variants; tests reject treating a minimum as a general price. `golden-67` is https://goldenultra.ru/waltz/; corporate and transfer fees must not overwrite the individual entry fee.

Fixture tests never call the network. A transport test verifies that both fresh replies are required and failure of the identity reply never releases prices.

Limetime snapshots: https://racetime.online/orenburg/OPM2027-fine and https://racetime.online/Rutropa/Tropa2027. They contain explicit named price lists. The global minimum is a child ticket and must not become the adult half-marathon fee; the numbered trail codes must not replace the published kilometre lengths.

HTML snapshots omit unrelated executable scripts and analytics. Event JSON-LD and the TopList JSON hydration table are retained; parser results were compared before and after stripping. `toplist-95` is https://toplist.run/race/khimkinskii-les-2027-yubilei-2027; its named current fees and dated future fees are tested independently of footer donation amounts.
