// Missions to start from. Each one shows a different thing the system can do.
export const EXAMPLES = [
  { text: 'Take A-037 and D-006 to the dock, but D-006 has to arrive first', shows: 'Two boxes with an order' },
  { text: 'Swap A-032 with A-043, and at the same time take D-006 to the dock', shows: 'A trade and a delivery' },
  { text: 'Move 3 boxes from rack A3-1 level 2 to staging', shows: 'A number, and the planner picks which' },
  { text: 'Swap A-037 with D-006, and A-042 with D-038', shows: 'The first plan is sent back' },
  { text: 'Take A-037 to the dock, then inspect zone B', shows: 'jackal1 has a job too' },
  { text: 'ودّي A-037 للـ dock، ولو الطريق اتقفل ودّيه zone C', shows: 'In Arabic, with a second choice' },
  { text: 'Swap D-006 with A-111', shows: 'Not possible, so it is refused' },
];
