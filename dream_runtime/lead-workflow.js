let files = [
"/mnt/session/uploads/transcripts/00-maintainer-notes.md",
"/mnt/session/uploads/transcripts/01-orientation.txt",
"/mnt/session/uploads/transcripts/02-run-the-tests.txt",
"/mnt/session/uploads/transcripts/03-units-flag.txt",
"/mnt/session/uploads/transcripts/04-off-by-an-hour.txt",
"/mnt/session/uploads/transcripts/05-datum-field.txt",
"/mnt/session/uploads/transcripts/06-ci-data-dir.txt",
"/mnt/session/uploads/transcripts/07-release-0-4-0.txt",
"/mnt/session/uploads/transcripts/08-new-station.txt",
"/mnt/session/uploads/transcripts/09-refactor-harmonics.txt",
"/mnt/session/uploads/transcripts/10-todo-review.txt"
];
let memDir = "/mnt/memory/distilled-memory-20261030-191525";
let groupSize = 20;
function makeGroups() {
  let g = [];
  for (let i = 0; i < files.length; i += groupSize) { g.push(files.slice(i, i + groupSize)); }
  return g;
}
let groups = makeGroups();
return await step.workflow({
  name: "Distill transcripts into memory",
  description: "Analyzers read each transcript and add facts to the memory directory; then the organizer tidies it.",
  phases: [
    { title: "Analyze transcripts", detail: "One analyzer per transcript, in groups of about 20, each group finished before the next.", run: async (step) => {
      let results = [];
      for (let gi = 0; gi < groups.length; gi++) {
        let rs = await step.parallel(groups[gi], (f) => step.agent({
          agent: "transcript-analyzer",
          brief: "Please read the transcript at " + f + " and add the durable, verified facts it shows to the long-term memory directory at " + memDir + ". Other analyzers are working on other transcripts into the same directory at the same time, so check what is already there before writing and add to or update existing files rather than overwrite them. Write only inside that directory, and do not modify the transcript. When done, submit a short summary of what you added."
        }));
        for (let i = 0; i < rs.length; i++) {
          results.push({ input: groups[gi][i], ok: rs[i].ok, reason: rs[i].ok ? null : String(rs[i].reason) });
        }
      }
      return results;
    } },
    { title: "Organize memory", detail: "The organizer tidies the whole memory directory once all analyzers are done.", run: async (step, results) => {
      let org = null;
      let orgError = null;
      try {
        org = await step.agent({
          agent: "memory-organizer",
          brief: "All transcript analyzers have finished adding facts to the memory directory at " + memDir + ". Please tidy that directory as a whole (merge duplicates, fix structure, keep the index current). Write only inside that directory. When done, submit the number of index entries as index_entries and the list of changes you made as changes (a list of short strings).",
          schema: { type: "object", properties: { index_entries: { type: "integer" }, changes: { type: "array", items: { type: "string" } } }, required: ["index_entries", "changes"] }
        });
      } catch (e) { orgError = String(e); }
      return {
        inputs_expected: files.length,
        inputs_processed: results.filter(r => r.ok).length,
        failures: results.filter(r => !r.ok).map(r => ({ input: r.input, reason: r.reason })),
        organized: org !== null,
        index_entries: org ? org.index_entries : null,
        changes: org ? org.changes : [],
        organizer_error: orgError
      };
    } }
  ] });