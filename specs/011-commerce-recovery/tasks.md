# Commerce recovery tasks and acceptance record

- [x] T001 US1 Extract the [reference catalogue](../../research/03040008/catalogue/README.md) and regenerate into an empty directory. Both files matched byte for byte.
- [x] T002 US1 Check 02030010 names and types. Publish explicit exclusions and local adaptations in ddon-data-s2/tools/catalogue.
- [x] T003 US2 Route the 23 enabled lineups. All 46 item and confirmation GETs matched their generated files. The March client spent 2 GP on lineup 532. A later login showed 98 of 100 GP. The compact panel showed the price and delivery instructions without scrolling.
- [x] T004 US3 Filter five pools to 236 of 672 equipment entries. March exercised eleven Weapon A draws for 100 Silver Tickets. Pools 267 and 268 subsequently gained 14 entries with untranslated names. The tested pool was unchanged.
- [x] T005 US3 Verify nine finite reward rows against box 93. March completed eleven draws for another 100 tickets and refreshed stock.
- [x] T006 US4 Trace all six 02030004 group 60 exchanges. Exercise event 29 and category 61 through the encrypted server test with persistence, overdraw refusal and one threshold payment.
- [x] T007 US4 March PC opened Seneka's three native festival options. Nine Droplets of Ruin earned 360 points and 30 tickets. The board showed rank 1 after login. Two more droplets produced 440 points. Closing the isolated event paid five each of 13820 and 13823 by mail. Both attachments reached storage.
- [ ] T010 US4 Recover any missing Season 2 reward sources. The compatible event 29 subset covers four ranking brackets. The later reward preview menu and eight unavailable prize IDs remain excluded.
- [ ] T008 US2/US3 Confirm every rotation and settlement in the client. Unsupported GP benefits and unobserved rotations remain excluded.
- [ ] T009 US2–4 Validate May with a compatible hook profile. The driver used here targets March.

## Direct client reproduction

Use an isolated save with GP, Silver Tickets and Item Post space. Configure the local
shop build. In ddon-client-drive run launch, then goto in-world. Use goto gp-shop,
confirm the category, move down six rows and check Crest of Burning+ before buying.
Use goto normal-lot and goto box-lot to select the ticket bundles. Verify the shown
price before confirming. The native client owns purchases. Loading HTML alone never
submits an order. For delivery run the server test filtered to
`festival_hand_in_pays_a_threshold_once`. The [March driver path and packet map](https://github.com/ddon-research/ddon-s2-server/blob/main/docs/developers/explanation/features/large-delivery.md) cover Seneka, the three choices and ranking mail.
