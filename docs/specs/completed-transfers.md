# Clear transfers when their USB source disconnects

## Behavior

- Show active and queued jobs with progress and controls, including when the
  source disappears before the operation reports a final result.
- Show one compact success message per connected source. Keep actionable
  failures and warnings from that connection in the main list.
- Clear the source's message and inactive cards on the next device discovery
  after unplugging. Reconnecting a source with the same USB ID starts a fresh
  view. A service restart also starts a fresh view.
- Keep saved records and their recovery, organization, and confirmed deletion
  actions available in the collapsed Transfer history section. Older records
  without a connection ID appear in history unless active.

## Work and acceptance checks

1. Assign a display identifier on discovery and record it when a source is
   used. The identifier stays constant across scans of a connected source
   and changes when the source is rediscovered after an absence.
2. Use that identifier to render compact successes and current issues. A
   completed job clears its progress bars independently of other jobs.
3. Exercise copy, queue, resume, cleanup, and history recovery in the browser
   test. Simulate unplugging and reconnecting with the same USB ID. Verify
   the main display clears and the old records remain accessible in history.
