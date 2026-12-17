# Feature Specification: Recover the shop, Treasure Lots and large deliveries

**Status** In progress · **Builds** PC 02030004 and 02030010 · **Evidence** 03040008 and archived announcements

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Rebuild a traceable catalogue (Priority: P1)

A researcher can reproduce the observed products, pools and events without reading individual captures.
Given the preserved corpus, when extracted twice, the catalogue is byte-identical.
Each observation leads back to a source. No player names, account identifiers or live credentials are exported.

### User Story 2 - Inspect and purchase an item (Priority: P2)

A player opens Online Shop, checks a product and confirms a price. The item appears
in Item Post and one debit survives login. Cancelling leaves the wallet unchanged.

### User Story 3 - Draw a normal or finite lot (Priority: P3)

Players can inspect the available rewards, choose an offered settlement and draw once
or eleven times. Every award belongs to the displayed pool. Finite stock persists until
an explicit reset. An exhausted pool cannot debit the player.

### User Story 4 - Contribute to a large delivery (Priority: P4)

Given an active festival, a player sees eligible items and points. A valid hand-in
removes only the requested quantity and updates totals and rank. Rewards can be claimed
once per threshold. Outside the event, no items are taken.

### Edge Cases

Missing artwork, ambiguous item names, unsupported benefits, unavailable items, stale
prices, insufficient balance, full storage, concurrent attempts and event expiry
must never silently change awards or debit an unsuccessful order.

## Requirements *(mandatory)*

### Functional Requirements

- FR-01 Preserve build, source, identifiers, displayed prices, probabilities and stock separately from adaptations.
- FR-02 Report unsupported entries and exclude them from live purchase options.
- FR-03 Serve product details and confirmation terms for each enabled offer without contacting retired services.
- FR-04 Validate settlement, price, quantity, capacity and stock before committing the entire order.
- FR-05 Keep normal and finite draws distinct. Explain any changes in pool composition and odds.
- FR-06 Validate event identity, NPC, dates, eligibility, totals, rankings and claim boundaries before enabling hand-ins.
- FR-07 Test direct client navigation, record actual server replies and separate observed results from untested paths.

### Key Entities *(include if feature involves data)*

Display offer and lineup, historical notice, draw group, settlement, reward pool,
finite stock, delivery category, contribution, ranked result and reward claim.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- SC-01 Account for 122 distinct displays, five normal pools, box 93 and festival 29 in the baseline corpus.
- SC-02 Every enabled product has a reachable detail page and a verifiable delivery target.
- SC-03 No excluded item can be drawn. A rejected transaction leaves balances, stock and inventory unchanged.
- SC-04 Demonstrate one complete festival contribution and one duplicate claim refusal before declaring delivery playable.
- SC-05 Record results separately for the two PC builds. Untested builds remain explicitly marked.

## Assumptions

Shipment covers local gameplay. Real payment and account services, benefits without an
implementation and undocumented historical rotations remain outside the playable catalogue.
Season 3 data alone cannot establish Season 2 availability or packet layouts.
