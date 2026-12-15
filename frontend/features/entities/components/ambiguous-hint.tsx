import { InfoHint } from "@/features/graph/components/graph-controls";

/** What marking a name ambiguous does: in the Verify intro and beside the Resolve "Show" filter. */
export function AmbiguousHint() {
  return (
    <InfoHint
      className="inline-flex align-middle"
      text={
        <>
          <p>
            <b>Ambiguous</b> is for a name that could be several entities, such as a surname two people share. Only the
            text around each mention can say which.
          </p>
          <p>
            The name leaves this list and stays unresolved. Its suggestions are kept: open a mention in its text to link
            that one mention when the context makes it clear. Resolution never decides it for you.
          </p>
          <p>Find it again under the Ambiguous filter in Resolve, and reopen it there.</p>
        </>
      }
    />
  );
}
