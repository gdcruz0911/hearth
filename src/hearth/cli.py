from __future__ import annotations

import argparse
import fcntl
import json
import os
import shlex
import signal
import sqlite3
import socket
import stat
import sys
import threading
import time
from pathlib import Path

from . import maintenance, tools
from .domain import (
    CollectionHealth,
    DocumentInspection,
    ImportedDocument,
    ImportError,
    ImportSummary,
    SourceImportPlan,
    SourceImportResult,
)
from .embedding import EmbeddingError, FlatVectorIndex, IndexError, MLXEmbedder
from .evaluation import (
    EvaluationCorpusError,
    LABELS,
    SCORED_LABELS,
    append_outcomes,
    evaluate_corpus,
    load_evaluation_corpus,
    record_question_set,
)
from .retrieval import MLXLocalReranker, RerankerError
from .runtime import (
    RuntimeProfile,
    RuntimeProfileError,
    default_source_roots,
    hearth_home,
    load_runtime_profile,
    write_runtime_profile,
)
from .service import HearthService
from .store import NewerDatabaseError, SQLiteStore, current_database_problem
from .web import HearthWebServer, _document_payload
from .workbench import ask, evals, google, projects, sessions, stats, tasks, transcript, usage


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Local-only, evidence-bound knowledge hub.",
        epilog=(
            "Common workflow:\n"
            "  import <local-file>  Add one note or PDF.\n"
            "  health               Check collection attention items.\n"
            "  search <question>    Answer from cited evidence.\n"
            "  list                 Find document IDs to inspect.\n"
            "Run a command with --help to see its arguments."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--profile", type=Path, help="Private JSON runtime profile. Explicit options override it.")
    # ADR-0040: only for hearth.install's own update steps, which run inside the updater's lock instead of taking one.
    parser.add_argument("--maintenance-fd", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--database", type=Path, help="Private SQLite provenance database.")
    parser.add_argument(
        "--source-root",
        type=Path,
        action="append",
        help="Connected local folder to scan after explicit preview and approval. May be repeated.",
    )
    parser.add_argument(
        "--ocr-output-directory",
        type=Path,
        help="Private local scratch directory for OCRmyPDF. Enables local OCR fallback.",
    )
    parser.add_argument(
        "--retain-ocr-output",
        action="store_true",
        help="Keep OCR-derived PDFs in --ocr-output-directory for local inspection.",
    )
    parser.add_argument(
        "--embedding-model",
        type=Path,
        help="Pre-provisioned local MLX embedding model directory. Requires --index-directory.",
    )
    parser.add_argument(
        "--index-directory",
        type=Path,
        help="Private local directory for the derived semantic index. Requires --embedding-model.",
    )
    parser.add_argument(
        "--reranker-model",
        type=Path,
        help="Pre-provisioned local MLX reranker directory. Enables reranking retrieved evidence.",
    )
    parser.add_argument(
        "--relationship-minimum-score",
        type=_relationship_minimum_score,
        help="Minimum cosine similarity for a semantic map relationship, from 0 to 1.",
    )
    subcommands = parser.add_subparsers(dest="command", required=True)
    importer = subcommands.add_parser("import", help="Import a local note or configured PDF.")
    importer.add_argument("path")
    search = subcommands.add_parser("search", help="Answer from retrieved evidence or abstain.")
    search.add_argument("question")
    search.add_argument("--json", action="store_true", help="Print one JSON value: status, accepted evidence with provenance, and unaccepted candidates.")
    search.add_argument("--keyword", action="store_true", help="Search keywords only (BM25), for exact identifiers such as flags or ADR numbers.")
    recall = subcommands.add_parser(
        "recall", help="Search only the profile's recall roots, for agents, and print one JSON value like search --json."
    )
    recall.add_argument("question")
    recall.add_argument("--keyword", action="store_true", help="Search keywords only (BM25), for exact identifiers.")
    reindexer = subcommands.add_parser("reindex", help="Re-extract and replace one document's derived index.")
    reindexer.add_argument("path")
    remover = subcommands.add_parser("remove", help="Remove a document and its derived records.")
    remover.add_argument("path")
    usage.add_parser(subcommands)
    ask.add_parser(subcommands)
    tasks.add_parser(subcommands)
    evals.add_parser(subcommands)
    stats.add_parser(subcommands)
    google.add_parser(subcommands)
    lister = subcommands.add_parser("list", help="List imported documents without document text or source paths.")
    lister.add_argument("--json", action="store_true", help="Print the imported documents as one JSON array.")
    healther = subcommands.add_parser(
        "health", help="Summarize private collection health without document text or source paths."
    )
    healther.add_argument("--json", action="store_true", help="Print the collection health report as one JSON value.")
    inspector = subcommands.add_parser("inspect", help="Inspect one document's local provenance metadata.")
    inspector.add_argument("document_id", type=int)
    inspector.add_argument("--json", action="store_true", help="Print the document's provenance metadata as one JSON value.")
    sources = subcommands.add_parser("sources", help="Preview or import supported files from connected local folders.")
    sources.add_argument("action", choices=("preview", "import"))
    tools_report = subcommands.add_parser("tools", help="Report which tools Hearth can find, and whether local inference can run.")
    tools_report.add_argument("--json", action="store_true", help="Print one JSON object.")
    web = subcommands.add_parser("web", help="Run the local Hearth web interface on this Mac only.")
    web.add_argument("--port", type=_port, help="Loopback port to use (default: 8765).")
    web.add_argument("--no-open", action="store_true", help="Do not open the local interface in the default browser.")
    web.add_argument("--desktop", action="store_true",
                     help="For the Hearth app: bind a free port and hand the session to --handshake-fd instead of printing a link.")
    web.add_argument("--handshake-fd", type=int, help="With --desktop, the inherited file descriptor the app reads the session from.")
    evaluator = subcommands.add_parser("evaluate", help="Run a local synthetic or public evaluation corpus.")
    evaluator.add_argument("corpus", type=Path)
    recorder = subcommands.add_parser(
        "evaluate-questions", help="Record every retrieval stage for a labeled question set against the current collection."
    )
    recorder.add_argument("question_set", type=Path)
    recorder.add_argument("--out", type=Path, required=True, help="JSON Lines file for one record per question.")
    profile = subcommands.add_parser("profile", help="Create one private runtime profile for repeatable Hearth commands.")
    profile_commands = profile.add_subparsers(dest="profile_command", required=True)
    profile_create = profile_commands.add_parser("create", help="Create a new profile without overwriting an existing file.")
    profile_create.add_argument("path", type=Path)
    profile_create.add_argument("--database", type=Path, required=True,
                                help="An existing, current Hearth database, which is checked without being changed.")
    profile_create.add_argument("--create-database", action="store_true",
                                help="Create a new, empty knowledge base at --database, which must not exist yet.")
    profile_create.add_argument("--embedding-model", type=Path)
    profile_create.add_argument("--index-directory", type=Path)
    profile_create.add_argument("--reranker-model", type=Path)
    profile_create.add_argument("--ocr-output-directory", type=Path)
    profile_create.add_argument("--retain-ocr-output", action="store_true")
    profile_create.add_argument("--relationship-minimum-score", type=_relationship_minimum_score, default=0.72)
    profile_create.add_argument("--recall-root", action="append", type=Path, default=[],
                                help="A folder whose documents agents may receive as recall. Repeat for more.")
    profile_create.add_argument(
        "--source-root",
        type=Path,
        action="append",
        help="Connected local folder. Defaults to Desktop, Documents, and Downloads when omitted.",
    )
    args = parser.parse_args(argv)
    if os.environ.get("HEARTH_HOME") and not Path(os.environ["HEARTH_HOME"]).expanduser().is_absolute():
        parser.error("HEARTH_HOME must be an absolute path, so every Hearth process and agent uses the same folder.")
    args.launcher = os.getppid()  # Taken first, so an app that dies during startup is still noticed.
    command = " ".join(filter(None, (args.command, getattr(args, f"{args.command}_command", None))))
    if args.maintenance_fd is not None:
        if tasks.refused_inside_task("work inside a Hearth update"):
            return 1
        try:
            maintenance.adopt(args.maintenance_fd, hearth_home())
        except maintenance.NotHeld as exc:
            parser.error(f"{exc}\nNext: --maintenance-fd is only for the update's own steps; run the command without it.")
        return _run(parser, args)
    if not maintenance.writes(command):
        return _run(parser, args)
    try:
        with maintenance.writing(hearth_home()):  # ADR-0038: held for the whole command, so no update starts under it.
            return _run(parser, args)
    except maintenance.Held as exc:
        given = sys.argv[1:] if argv is None else argv
        tasks.record_refused_resume(given)  # A dashboard resume is continued after the update, without the person's action again.
        # An interrupted update's refusal names its own next step, recovering; otherwise the command waits out the update.
        print(exc if "\nNext:" in str(exc) else f"{exc}\nNext: once the update finishes, hearth {shlex.join(given)}", file=sys.stderr)
        return 1


def _require_desktop_profile(parser: argparse.ArgumentParser, path: Path | None, profile: RuntimeProfile, default: Path,
                             given: list[str]) -> None:
    """The app's backend reads its data only from a profile that names an existing database, never from its working folder."""
    if path is None:
        parser.error(f"Hearth has no profile at {default}.\n"
                     f"Next: open the Hearth app to set one up, or run hearth profile create {default} --database <file>.")
    if given:
        parser.error(f"{', '.join(given)} do not apply with --desktop: the profile at {path} chooses the data.")
    if profile.database is None:
        parser.error(f"{path} names no database.\nNext: add \"database\" to {path}.")
    if not profile.database.is_file():
        parser.error(f"{path} names {profile.database}, which does not exist, so Hearth will not open an empty one there.\n"
                     f"Next: restore that file, or point {path} at your database.")


def _writable_pipe(fd: int) -> bool:
    """The app's pipe, never a standard stream or a file, where the secrets would be shown or saved (ADR-0038).

    Electron's Node gives a child an unnamed socket pair rather than a pipe, which is just as private; a named or network
    socket is refused, since something else could connect to it.
    """
    try:
        mode = os.fstat(fd).st_mode
        if stat.S_ISSOCK(mode):
            with socket.socket(fileno=os.dup(fd)) as inherited:
                return fd > 2 and inherited.family == socket.AF_UNIX and not inherited.getsockname() and not inherited.getpeername()
        return fd > 2 and stat.S_ISFIFO(mode) and fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE in (os.O_WRONLY, os.O_RDWR)
    except OSError:
        return False


def _stop_when_orphaned(server: HearthWebServer, parent: int) -> None:
    while os.getppid() == parent:  # ponytail: polls once a second; a pipe from the app would be instant.
        time.sleep(1)
    server.request_stop()


def _run(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    if args.command == "usage":
        return usage.run(args)
    if args.command in ("task", "open", "loop"):
        return tasks.run(args)
    if args.command in ("review-eval", "verify-eval"):
        return evals.run(args)
    if args.command == "stats":
        return stats.run(args)
    if args.command == "ask":
        return ask.run(args)
    if args.command == "google":
        return google.run(args)
    if args.command == "profile":
        if args.path.expanduser().exists():
            parser.error(f"{args.path} already exists, and Hearth never overwrites a profile.\nNext: edit it, or choose another path.")
        if args.create_database:
            if args.database.expanduser().exists() or args.database.expanduser().is_symlink():
                parser.error(f"{args.database} already exists, so Hearth will not create a new knowledge base there.\n"
                             "Next: drop --create-database to use it, or choose a new path.")
        elif problem := current_database_problem(args.database.expanduser()):
            parser.error(f"{problem}\nNext: choose a current Hearth database, or add --create-database for a new knowledge base.")
        if (args.embedding_model is None) != (args.index_directory is None):
            parser.error("--embedding-model and --index-directory must be provided together.")
        if args.retain_ocr_output and args.ocr_output_directory is None:
            parser.error("--retain-ocr-output requires --ocr-output-directory.")
        created = args.database.expanduser().resolve() if args.create_database else None
        if created is not None:
            # The knowledge base comes first, so a profile is only ever published once the database it names exists; a
            # failure leaves no profile behind, and the same command can be run again with another location.
            try:
                SQLiteStore(created).close()
            except (OSError, sqlite3.Error) as exc:
                parser.error(f"Hearth could not create a knowledge base at {args.database}: {exc}.\n"
                             "Next: choose a folder you can write to, and run the command again.")
        try:
            profile_path = write_runtime_profile(
                args.path,
                RuntimeProfile(
                    database=args.database,
                    embedding_model=args.embedding_model,
                    index_directory=args.index_directory,
                    reranker_model=args.reranker_model,
                    ocr_output_directory=args.ocr_output_directory,
                    retain_ocr_output=args.retain_ocr_output,
                    relationship_minimum_score=args.relationship_minimum_score,
                    source_roots=tuple(args.source_root) if args.source_root else default_source_roots(),
                    recall_roots=tuple(args.recall_root),
                ),
            )
        except RuntimeProfileError as exc:
            if created is not None:
                created.unlink(missing_ok=True)  # Only the empty database this command just made, so it can be run again.
            parser.error(str(exc))
        print(f"Created private runtime profile: {profile_path}")
        return 0
    # <HEARTH_HOME>/profile.json is the default, so the app and every terminal use the same data; an explicit --profile wins,
    # and command-line options still override what a profile says. A default that is present but broken is reported, never
    # replaced by another database. A link counts as present even when its target is gone.
    default = hearth_home() / "profile.json"
    profile_path = args.profile if args.profile is not None else default if default.is_symlink() or default.exists() else None
    try:
        profile = load_runtime_profile(profile_path) if profile_path is not None else RuntimeProfile()
    except RuntimeProfileError as exc:
        parser.error(f"{profile_path}: {exc}\nNext: fix {profile_path}, or pass --profile with another one.")
    given = [flag for flag, value in (("--database", args.database), ("--embedding-model", args.embedding_model),
                                      ("--index-directory", args.index_directory), ("--reranker-model", args.reranker_model)) if value]
    args.database = args.database or profile.database or Path(".hearth/hearth.sqlite")
    args.source_roots = tuple(args.source_root) if args.source_root else profile.source_roots
    # Recall roots come only from the profile, so a command line cannot widen what agents receive.
    args.recall_roots = profile.recall_roots
    if args.command == "recall" and not args.recall_roots:
        parser.error("No recall roots are set, so Hearth will not hand documents to agents. "
                     "Next: add recall_roots to your runtime profile.")
    args.embedding_model = args.embedding_model or profile.embedding_model
    args.index_directory = args.index_directory or profile.index_directory
    args.reranker_model = args.reranker_model or profile.reranker_model
    if args.command == "tools":
        return _print_tools(tools.report(args.embedding_model, args.reranker_model), args.json)
    args.ocr_output_directory = args.ocr_output_directory or profile.ocr_output_directory
    args.retain_ocr_output = args.retain_ocr_output or profile.retain_ocr_output
    args.relationship_minimum_score = (
        args.relationship_minimum_score
        if args.relationship_minimum_score is not None
        else profile.relationship_minimum_score
    )
    if (args.embedding_model is None) != (args.index_directory is None):
        parser.error("--embedding-model and --index-directory must be provided together.")
    if args.retain_ocr_output and args.ocr_output_directory is None:
        parser.error("--retain-ocr-output requires --ocr-output-directory.")
    if args.command == "web" and args.desktop and args.handshake_fd is None:
        parser.error("--desktop requires --handshake-fd, the pipe the Hearth app reads the session from.")
    if args.command == "web" and args.handshake_fd is not None and not args.desktop:
        parser.error("--handshake-fd is only for --desktop.")
    if args.command == "web" and args.desktop and args.port is not None:
        parser.error("--port does not apply with --desktop, which binds a free port.")
    if args.command == "web" and args.desktop and not _writable_pipe(args.handshake_fd):
        parser.error("--handshake-fd must be a writable pipe from the Hearth app, not a standard stream or a file.")
    if args.command == "web" and args.desktop:
        _require_desktop_profile(parser, profile_path, profile, default, given)
    service: HearthService | None = None
    try:
        semantic_index = (
            FlatVectorIndex(args.index_directory, MLXEmbedder(args.embedding_model))
            if args.embedding_model is not None
            else None
        )
        reranker = MLXLocalReranker(args.reranker_model) if args.reranker_model is not None else None
        service = HearthService(
            args.database,
            reranker=reranker,
            semantic_index=semantic_index,
            ocr_output_directory=args.ocr_output_directory,
            retain_ocr_output=args.retain_ocr_output,
            relationship_minimum_score=args.relationship_minimum_score,
        )
        if args.command == "import":
            _print_import_summary("Imported", service.import_with_summary(args.path))
        elif args.command == "reindex":
            _print_import_summary("Reindexed", service.reindex_with_summary(args.path))
        elif args.command == "remove":
            if service.remove_document(args.path):
                print("Removed.")
            else:
                print("No matching document found.")
                print("Next: run list to review imported documents and their IDs.")
        elif args.command == "list":
            documents = service.list_documents()
            if args.json:
                print(json.dumps([_document_payload(document) for document in documents]))  # Named fields only, as in the web API.
            else:
                _print_documents(documents)
        elif args.command == "health":
            health = service.collection_health()
            if args.json:
                print(json.dumps(_collection_health_json(health)))
            else:
                _print_collection_health(health)
        elif args.command == "inspect":
            inspection = service.inspect_document(args.document_id)
            if inspection is None:
                if args.json:
                    print(json.dumps({"error": f"No imported document with ID {args.document_id}."}))
                    print("Next: run list to review imported documents and their IDs.", file=sys.stderr)
                else:
                    print(f"No imported document with ID {args.document_id}.")
                    print("Next: run list to review imported documents and their IDs.")
                return 1
            if args.json:
                print(json.dumps(_document_inspection_json(inspection)))
            else:
                _print_document_inspection(inspection)
        elif args.command == "sources":
            plan = service.plan_source_import(args.source_roots)
            if args.action == "preview":
                _print_source_import_plan(plan)
            else:
                _print_source_import_result(service.import_source_plan(plan))
        elif args.command == "web":
            if tasks.refused_inside_task("run Hearth's dashboard, which can act for the person"):
                return 1
            if args.desktop and args.launcher == 1:  # Reparented to launchd: the app that started it is already gone.
                print("The Hearth app that started this backend has already quit.\nNext: open the Hearth app again", file=sys.stderr)
                return 1
            server = HearthWebServer(service, port=0 if args.desktop else args.port or 8765, source_roots=args.source_roots,
                                     workbench_tasks=tasks.dashboard_tasks,
                                     workbench_transcript=transcript.read, workbench_diff=transcript.diff,
                                     workbench_task_state=tasks.dashboard_task_state, workbench_task_action=tasks.dashboard_action,
                                     workbench_sessions=sessions, workbench_projects=projects, rebuild_state=hearth_home() / "rebuild.json")
            # A desktop shell stops its backend with SIGTERM: finish the current request, then shut down as Ctrl+C does.
            signal.signal(signal.SIGTERM, lambda signum, frame: server.request_stop())
            if args.desktop:
                # The app was opened from Finder with a bare PATH; every task, resumed loop, and tmux session it starts
                # inherits this one, so they find the tools a terminal would (ADR-0038). Only here: a terminal's PATH,
                # and a test suite run with the agents off it, stay as they are.
                os.environ["PATH"] = tools.with_tool_dirs(os.environ.get("PATH", ""))
                # ADR-0038: the secrets go only to the app's pipe, never to output, logs, or disk.
                with os.fdopen(args.handshake_fd, "w", encoding="utf-8") as pipe:
                    pipe.write(json.dumps(server.start_desktop_session()) + "\n")
                # A backend whose app crashed would hold the maintenance lock with no owner; it stops once it is orphaned.
                threading.Thread(target=_stop_when_orphaned, args=(server, args.launcher), daemon=True).start()
                print("Hearth's desktop backend is running on 127.0.0.1 only.", flush=True)
            else:
                print(f"Hearth is running locally at {server.url}", flush=True)
                print("It is bound to 127.0.0.1 only. Press Ctrl+C to stop it.", flush=True)
                if not args.no_open:
                    server.open_browser()
            # A turn a crashed backend left running is stopped and marked interrupted, never resent; in the background, since
            # stopping one can take seconds and the app is waiting for this backend.
            threading.Thread(target=sessions.recover, daemon=True).start()
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                signal.signal(signal.SIGTERM, signal.SIG_IGN)  # A second SIGTERM must not cut short the wait for a rebuild.
                sessions.stop_all()  # ADR-0041: quitting stops the app's direct turns; delegated tasks carry on.
                print("\nHearth web interface stopped.", flush=True)
                server.close()
        elif args.command == "evaluate":
            outcomes = evaluate_corpus(service, load_evaluation_corpus(args.corpus))
            log = append_outcomes(service, args.corpus, outcomes)
            for outcome in outcomes:
                detail = "" if outcome.passed else f": {'; '.join(outcome.errors)}"
                print(f"{outcome.case_id}: {'PASS' if outcome.passed else 'FAIL'}{detail}")
            passed_count = sum(outcome.passed for outcome in outcomes)
            print(f"Summary: {passed_count}/{len(outcomes)} cases passed.")
            print(f"Every run is appended to {log}.")
            return 0 if passed_count == len(outcomes) else 1
        elif args.command == "evaluate-questions":
            records = record_question_set(service, args.question_set)
            args.out.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
            _print_question_set_summary(records, args.out)
        elif args.command == "recall":
            print(json.dumps(service.search_report(args.question, keyword_only=args.keyword, within=args.recall_roots)))
        elif args.command == "search":
            if args.json:
                print(json.dumps(service.search_report(args.question, keyword_only=args.keyword)))
            else:
                _print_answer(service.answer(args.question, keyword_only=args.keyword))
    except (
        EmbeddingError,
        EvaluationCorpusError,
        ImportError,
        IndexError,
        RerankerError,
        RuntimeProfileError,
    ) as exc:
        parser.error(str(exc))
    except NewerDatabaseError as exc:  # A valid command that cannot run on this data (CLI-2), not invalid usage.
        print(exc, file=sys.stderr)
        return 1
    finally:
        if service is not None:
            service.close()
    return 0


def _port(value: str) -> int:
    try:
        port = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("The web port must be a number from 1 to 65535.") from exc
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("The web port must be a number from 1 to 65535.")
    return port


def _relationship_minimum_score(value: str) -> float:
    try:
        score = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Relationship minimum score must be a number from 0 to 1.") from exc
    if not 0 <= score <= 1:
        raise argparse.ArgumentTypeError("Relationship minimum score must be a number from 0 to 1.")
    return score


def _print_documents(documents: list[ImportedDocument]) -> None:
    if not documents:
        print("No imported documents.")
        print("Next: import <local-file>, then run health or search.")
        return
    for document in documents:
        print(
            f"{document.id}: {document.name} "
            f"(pages: {document.page_count}, chunks: {document.chunk_count}, OCR pages: {document.ocr_page_count})"
        )
    print("Next: inspect <document-id>, or search.")


def _print_import_summary(action: str, summary: ImportSummary) -> None:
    document = summary.document
    print(f"{action} document {document.id}: {document.name}")
    print(f"Extracted: {document.page_count} pages, {document.chunk_count} chunks, {document.ocr_page_count} OCR pages.")
    print(f"Semantic index: {summary.semantic_index_status}.")
    print(f"OCR artifacts: {summary.ocr_artifact_status}.")


def _print_source_import_plan(plan: SourceImportPlan) -> None:
    print("Connected folders")
    for root in plan.roots:
        if root.status == "ready":
            print(f"- {root.name}: {root.candidate_count} new supported files, {root.imported_count} already imported.")
        else:
            print(f"- {root.name}: unavailable.")
    if not plan.candidates:
        print("No new supported files are ready to import.")
        return
    print(f"Ready to import: {len(plan.candidates)} files.")
    for candidate in plan.candidates[:20]:
        print(f"- {candidate.path.name} ({candidate.source_root})")
    if len(plan.candidates) > 20:
        print(f"- {len(plan.candidates) - 20} additional files")
    print("Next: run sources import to index the currently eligible files.")


def _print_source_import_result(result: SourceImportResult) -> None:
    print(f"Imported: {len(result.imported)} files.")
    if result.failures:
        print(f"Needs review: {len(result.failures)} files could not be imported.")
        for failure in result.failures[:20]:
            print(f"- {failure.name}: {failure.message}")
        if len(result.failures) > 20:
            print(f"- {len(result.failures) - 20} additional files")
    print("Next: run health, open web, or preview sources again.")


def _print_tools(found: dict, as_json: bool) -> int:
    """Exit 1 when tasks cannot run: git is missing, or neither agent that implements is."""
    if as_json:
        print(json.dumps(found))
    else:
        width = max(len(tool["name"]) for tool in found["tools"])
        for tool in found["tools"]:
            where = f"{tool['path']}  {tool['version'] or 'version unknown'}" if tool["path"] else "missing"
            print(f"{tool['name']:<{width}}  {tool['purpose']}: {where}")
        inference = found["inference"]
        print(f"{'mlx':<{width}}  local embeddings and reranking: {'imports' if inference['mlx'] else 'cannot import: ' + inference['error']}")
        for role, model in inference["models"].items():
            state = "not set in the profile" if model is None else f"{model['path']} {'on disk' if model['on_disk'] else 'missing'}"
            print(f"{'':<{width}}  {role} model: {state}")
    missing = [tool["name"] for tool in found["tools"] if not tool["path"]]
    if missing:
        print(f"Missing: {', '.join(missing)}. Hearth looked in PATH and {', '.join(tools.TOOL_DIRS)}.\n"
              "Next: install what you need, or link it into one of those folders, then run hearth tools again", file=sys.stderr)
    return 0 if found["ready"] else 1


def _print_collection_health(health: CollectionHealth) -> None:
    print("Collection health")
    print(f"Documents: {health.document_count}")
    print(f"Pages: {health.page_count}")
    print(f"Chunks: {health.chunk_count}")
    print(f"OCR pages needing review: {health.ocr_page_count}")
    print(f"Source files unavailable: {health.unavailable_source_count}")
    print(f"Sources changed since import: {health.changed_source_count}")
    print(f"Sources requiring baseline reindex: {health.baseline_reindex_count}")
    print(f"Sources chunked by an older version: {health.stale_chunking_count}")
    print(f"Semantic index: {health.semantic_index_status}")
    if health.source_attention:
        print("Needs attention")
        for attention in health.source_attention:
            print(f"- Document {attention.document_id}: {attention.document_name} - {attention.status}")
            if attention.status == "source unavailable":
                print(
                    "  Next: restore the source file, or remove its stale collection record "
                    "and import the file from its new location."
                )
            elif attention.status == "chunking outdated":
                print(
                    "  Next: reindex this document so its chunks match the current chunker. "
                    "Search and the semantic map stay usable until you do."
                )
            else:
                print("  Next: reindex the source file when you are ready to refresh its extracted content.")
    if health.ocr_page_count:
        print("Next: run list, then inspect <document-id> to review OCR provenance.")
    if health.semantic_index_status == "needs reindex":
        print("Next: reindex the affected source document before searching semantically.")
    if not (health.ocr_page_count or health.source_attention or health.semantic_index_status == "needs reindex"):
        print("Next: import a document, or search the current collection.")


def _collection_health_json(health: CollectionHealth) -> dict:
    return {
        "document_count": health.document_count,
        "page_count": health.page_count,
        "chunk_count": health.chunk_count,
        "ocr_page_count": health.ocr_page_count,
        "unavailable_source_count": health.unavailable_source_count,
        "changed_source_count": health.changed_source_count,
        "baseline_reindex_count": health.baseline_reindex_count,
        "stale_chunking_count": health.stale_chunking_count,
        "semantic_index_status": health.semantic_index_status,
        "source_attention": [
            {
                "document_id": attention.document_id,
                "document_name": attention.document_name,
                "status": attention.status,
            }
            for attention in health.source_attention
        ],
    }


def _print_question_set_summary(records: list[dict], out: Path) -> None:
    for label in SCORED_LABELS:
        scored = [record for record in records if record["label"] == label and record["outcome"] != "not scored"]
        print(f"{label}: {sum(record['outcome'] == 'success' for record in scored)} of {len(scored)} succeeded")
    unscored = [record for record in records if record["outcome"] == "not scored"]
    by_label = ", ".join(f"{label} {sum(record['label'] == label for record in unscored)}" for label in LABELS
                         if any(record["label"] == label for record in unscored))
    print(f"Not scored: {len(unscored)}" + (f" ({by_label})" if by_label else ""))
    for record in unscored:
        if record.get("exclusion_reason"):
            print(f"  {record['id']}, labeled {record['label']}: excluded, {record['exclusion_reason']}")
    print("Contradicted premises and conflicting evidence are not evaluated by these results.")
    print(f"Records: {out}")


def _print_answer(answer) -> None:
    print("Answer")
    print(answer.text)
    if not answer.citations:
        print("No evidence-bound answer was available from the imported documents.")
        print("Next: try different terms, run health for source attention, or import another local document.")
        return
    print("Sources")
    for citation in answer.citations:
        source = f"- {citation.document_name}, page {citation.page_number}"
        if citation.section:
            source += f", section {citation.section}"
        source += f", chunk {citation.chunk_id}, {citation.extraction_method}"
        print(source)
        if citation.extraction_method == "ocr":
            confidence = f"{citation.ocr_confidence:.2f}" if citation.ocr_confidence is not None else "unavailable"
            print(f"  OCR warning: verify against the original document (confidence: {confidence}).")
        print(f"  Evidence: {citation.quote}")


def _print_document_inspection(inspection: DocumentInspection) -> None:
    document = inspection.document
    print(f"Document {document.id}: {document.name}")
    for page in inspection.pages:
        metadata = [
            f"section: {page.section or 'none'}",
            f"extraction: {page.extraction_method}",
            f"chunks: {len(page.chunks)}",
        ]
        if page.extraction_method == "ocr":
            confidence = f"{page.ocr_confidence:.2f}" if page.ocr_confidence is not None else "unavailable"
            metadata.extend((f"OCR confidence: {confidence}", "OCR warning: verify against the original document"))
        print(f"Page {page.page_number} ({', '.join(metadata)})")
        for chunk in page.chunks:
            print(f"  Chunk {chunk.id} (characters: {chunk.char_start}-{chunk.char_end})")


def _document_inspection_json(inspection: DocumentInspection) -> dict:
    document = inspection.document
    return {
        "id": document.id,
        "name": document.name,
        "page_count": document.page_count,
        "chunk_count": document.chunk_count,
        "ocr_page_count": document.ocr_page_count,
        "pages": [
            {
                "page_number": page.page_number,
                "section": page.section,
                "extraction_method": page.extraction_method,
                "ocr_confidence": page.ocr_confidence,
                "chunks": [
                    {"id": chunk.id, "char_start": chunk.char_start, "char_end": chunk.char_end}
                    for chunk in page.chunks
                ],
            }
            for page in inspection.pages
        ],
    }


if __name__ == "__main__":
    raise SystemExit(main())
