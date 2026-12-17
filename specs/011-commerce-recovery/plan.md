# Implementation plan

1. Extract allowlisted fields from decoded 03040008 traffic. Index recovered lot pages and members notices separately. Keep revisions and source paths, omit participant data.
2. In ddon-data-s2 join against 02030010 item names and emit an explicit compatibility report. In ddon-s2-server retain existing display keys. In ddon-shop generate narrow local product panels.
3. Filter captured normal lots against the client inventory. Compare settlement identifiers, quantities and weights. Verify finite stock independently.
4. Compare group 59 observations with PC group 60 classes. Require evidence for each request and response. Use an isolated save for transactional checks.
5. Exercise the March and May clients through ddon-client-drive without the launcher. Inspect replies and visible outcomes. Publish scoped changes to main.
