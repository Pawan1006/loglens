import { useCallback, useEffect, useRef } from 'react'
import { getInfo } from '../api/client'
import { useLoad } from '../hooks/useLoad'
import './HelpGuide.css'

// The guide: how to use LogLens, the limits, privacy, and fixes for common problems.
// The numbers come from the server (/api/v1/info), so this page cannot go out of date.
function HelpGuide() {
  const load = useCallback(() => getInfo(), [])
  const state = useLoad(load)
  const info = state.status === 'ready' ? state.data : null
  const model = info?.ai_model ?? 'the local model'

  // Move the focus to the title when the guide opens, so keyboard and screen reader users
  // start at the top of it.
  const titleRef = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    titleRef.current?.focus()
  }, [])

  return (
    <div className="help">
      <section className="card">
        <h2 ref={titleRef} tabIndex={-1}>
          How to use LogLens
        </h2>
        <p>
          LogLens reads a log file, finds the unusual moments, groups the errors, and ranks the
          services most likely to be the cause. Here is everything you need to use it.
        </p>
      </section>

      <section className="card">
        <h2>Quick start</h2>
        <ol className="help-steps">
          <li>
            <strong>Add your log.</strong> Choose a file and press Upload. If the times in your
            log have no time zone (for example 2026-03-01 10:15:00), type the zone they were
            written in, such as Asia/Kolkata. Otherwise leave UTC.
          </li>
          <li>
            <strong>Analyze it.</strong> Press &ldquo;Analyze this upload&rdquo;. A progress bar
            shows each stage. If other analyses are ahead of yours, yours waits in a queue first.
          </li>
          <li>
            <strong>Look at the timeline.</strong> It shows how many entries and errors there were
            over time, and marks the unusual moments LogLens found.
          </li>
          <li>
            <strong>Open an incident.</strong> An incident is a group of unusual moments that
            happened together. It lists the services most likely involved, best guess first, with
            the evidence behind each guess.
          </li>
          <li>
            <strong>Download a report</strong> as HTML, Markdown or JSON, to keep it or share it.
          </li>
          <li>
            <strong>Optional: an AI summary.</strong> If Ollama runs on your computer, you can ask
            the local model ({model}) for a short written summary of an incident. Everything else
            works without it.
          </li>
        </ol>
      </section>

      <section className="card">
        <h2>Which files work</h2>
        <ul className="help-list">
          <li>LOG, TXT, JSON, JSONL (one JSON object per line) and CSV files.</li>
          <li>
            Every entry needs a time LogLens can read. A level (INFO, ERROR and so on) and a
            service name are not required, but the results are much better when they are there.
          </li>
          <li>
            Uploading the same file again does not make a second copy: you get the one you
            already have.
          </li>
          <li>
            How long an analysis takes depends on the size of the file. In our tests on a laptop
            with 8 GB of memory, a 26 MB file took about a minute and a 79 MB file about three and
            a half minutes. You can leave the page: the analysis keeps running, and you can open
            it again from &ldquo;Your uploads&rdquo;.
          </li>
        </ul>
      </section>

      <section className="card">
        <h2>Limits on this server</h2>
        {state.status === 'loading' && <p className="muted">Loading the limits…</p>}
        {state.status === 'error' && <p className="error">{state.message}</p>}
        {info !== null && (
          <ul className="help-list">
            <li>{`Largest file: ${info.max_upload_size_mb} MB.`}</li>
            <li>{`Uploads you can keep at the same time: ${info.max_uploads_per_visitor}.`}</li>
            <li>
              {`Analyses waiting or running at the same time: ${info.max_active_jobs_per_visitor}.`}
            </li>
            <li>
              {`Your history stays visible in this browser for at least ${info.session_days} days after your first upload.`}
            </li>
          </ul>
        )}
        <h3>What if I reach a limit?</h3>
        <ul className="help-list">
          <li>
            <strong>Too many uploads.</strong> Nothing is lost and nothing is deleted for you.
            Delete an upload you no longer need from &ldquo;Your uploads&rdquo; and the slot is
            free again. Opening results, analyzing again and downloading reports keep working.
          </li>
          <li>
            <strong>Too many analyses at once.</strong> Wait until one of them finishes, then
            start the next one.
          </li>
          <li>
            <strong>File too large.</strong> Cut the log to the time around the problem and upload
            that part.
          </li>
        </ul>
      </section>

      <section className="card">
        <h2>Your uploads and your history</h2>
        <ul className="help-list">
          <li>
            There is no login. LogLens remembers your browser with a small cookie, and the
            &ldquo;Your uploads&rdquo; list shows what belongs to it.
          </li>
          <li>
            Your uploads and results stay on the server until you delete them. LogLens never
            deletes them for you.
          </li>
          <li>
            Nobody else can see your uploads, results or reports. For other people they do not
            exist.
          </li>
          <li>
            If you clear your cookies, use a private window, or open LogLens in another browser,
            you start with an empty list. Your old files are still stored, but that browser can no
            longer reach them.
          </li>
          <li>Two people who share one browser profile share one list.</li>
          <li>
            To remove an upload for good, use Delete. This removes the file and all its results.
            It cannot be undone, and reports you already downloaded are not affected.
          </li>
        </ul>
      </section>

      <section className="card">
        <h2>Privacy</h2>
        <ul className="help-list">
          <li>
            Your logs are handled on the computer or server that runs LogLens. They are not sent to
            any outside service.
          </li>
          <li>
            Before anything is saved, common secrets such as email addresses, IP addresses, tokens,
            card numbers, passwords and private keys are replaced by placeholders such as [EMAIL]
            and [IP].
          </li>
          <li>
            The optional AI summary comes from a model on the same machine. It may be wrong, and
            the evidence on the page is always the source of truth. Built with Llama.
          </li>
          <li>Only upload logs that you are allowed to analyze.</li>
        </ul>
      </section>

      <section className="card">
        <h2>How to read the results</h2>
        <ul className="help-list">
          <li>
            <strong>Severity</strong> (low, medium, high) says how strong the unusual moments were.
          </li>
          <li>
            <strong>Confidence</strong> (low, medium, high) says how well the evidence supports a
            guess.
          </li>
          <li>
            The ranking is a list of <strong>likely causes, not proof</strong>. Use it to decide
            where to look first, then check the log around the first unusual moment.
          </li>
        </ul>
      </section>

      <section className="card">
        <h2>If something goes wrong</h2>
        <dl className="help-faq">
          <dt>The badge says &ldquo;Backend: offline&rdquo;.</dt>
          <dd>
            The LogLens server is not running. Start it (or run docker compose up) and reload the
            page.
          </dd>
          <dt>&ldquo;No incidents found&rdquo;.</dt>
          <dd>
            The log may simply be calm. Look at the timeline, and check that you chose the right
            time zone when you uploaded. A wrong zone shifts every time.
          </dd>
          <dt>&ldquo;No log entries could be read&rdquo;.</dt>
          <dd>
            LogLens found no lines with a readable time. Check the time format of the file.
          </dd>
          <dt>I cannot delete an upload: &ldquo;still being analyzed&rdquo;.</dt>
          <dd>Wait until the analysis is finished, then delete it.</dd>
          <dt>The AI summary does not appear.</dt>
          <dd>
            Ollama is probably not running, or the model is missing (run ollama pull {model}). The
            rule-based explanation is always shown without it.
          </dd>
          <dt>My uploads are gone.</dt>
          <dd>
            You are probably in another browser, in a private window, or the cookies were cleared.
            Open LogLens in the browser you used before.
          </dd>
        </dl>
      </section>
    </div>
  )
}

export default HelpGuide