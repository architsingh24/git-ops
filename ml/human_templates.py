"""
Everyday-language training sentences.

ml/templates.py has mostly command-style sentences ("list branches of X").
People rarely type like that. They ask questions ("is X still maintained?"),
hint at what they want ("I wanna look at the code of X"), describe their goal
("thinking of contributing to X..."), use slang and abbreviations ("rn",
"u", "pls", "lemme") and skip words. These templates cover that.

Same format as ml/templates.py: (tool, tier, templates), with the same
{slots}. They were written after evals/human_cases.jsonl, in different words,
and use none of its repositories.

The small-talk and off-topic side of everyday language comes from the public
CLINC150 dataset instead (ml/data/clinc150, see ml/build_dataset.py).
"""

HUMAN_GROUPS = [
    ("search_repos", 1, [
        "anything on github for {query}?", "i'm hunting for a {query} project, ideas?",
        "what do people use for {query} these days", "is there an open source tool for {query}",
        "suggest a few repos for {query}", "need some {query} stuff from github",
        "which repo should i look at for {query}", "got recommendations for {query}?",
        "what's trending for {query}", "show me what exists for {query}",
        "i want to build something with {query}, any starter projects",
        "best {query} libs?", "{query} repos pls", "lemme see some {query} projects",
    ]),
    ("get_repo_info", 0, [
        "whats the main branch called in {repo}", "who's the owner of {repo}",
        "quick summary line for {repo}, like the description", "when was {repo} made and by whom",
        "what's {repo}'s homepage and description", "basic details on {repo} pls",
    ]),
    ("get_repo_info", 1, [
        "what's {repo} about", "never heard of {repo}, what is it", "explain {repo} in one line",
        "what does the {repo} project do", "{repo}?? what's that",
    ]),
    ("get_repo_stats", 1, [
        "is {repo} popular", "how many people starred {repo}", "how famous is {repo}",
        "number of stars on {repo} rn", "watchers and stars for {repo}?",
        "how many open issues and prs does {repo} have right now", "is {repo} big or tiny",
        "give me the numbers on {repo}", "how many forks has {repo} got",
    ]),
    ("generate_repo_summary", 1, [
        "everything about {repo} in one go", "deep dive on {repo} please",
        "should i use {repo}? give me the full picture", "complete report on {repo}",
        "i'm evaluating {repo} for work, tell me all the important stuff",
        "full profile of {repo}: stars, people, languages, license, all of it",
        "brief me on {repo} like i'm new to it",
    ]),
    ("summarize_readme", 1, [
        "what's in the readme of {repo}", "gist of the {repo} readme?", "skim the readme of {repo} for me",
        "how do you install {repo}, check the readme", "readme summary {repo} pls",
        "what does {repo} say about itself in the readme", "give me the short version of {repo}'s readme",
        "how do i use {repo}? look at its readme",
    ]),
    ("get_contributors", 1, [
        "who maintains {repo}", "who's behind {repo}", "who does most of the work on {repo}",
        "top committers in {repo}?", "which people contribute the most to {repo}",
        "who built {repo}", "the core team of {repo}, who are they", "most active devs on {repo}",
    ]),
    ("get_language_breakdown", 1, [
        "which language is {repo} in", "is {repo} python or rust or what",
        "how much javascript is in {repo}", "language split for {repo}",
        "what code is {repo} made of", "is {repo} mostly typescript",
        "what percent of {repo} is go", "programming languages in {repo}?",
    ]),
    ("get_topics", 0, [
        "what's {repo} tagged as", "topic tags on {repo}?", "what categories is {repo} listed under",
        "keywords / topics for {repo}", "which topics did {repo} add on github",
    ]),
    ("get_license", 0, [
        "can i use {repo} at work, license?", "is {repo} open source? which license",
        "what are the license terms of {repo}", "is {repo} gpl", "what licence does {repo} use",
        "am i allowed to reuse code from {repo}", "{repo} license?", "is {repo} free to use commercially",
    ]),
    ("get_releases", 1, [
        "latest version of {repo}?", "what's the current release of {repo}", "did {repo} release anything new",
        "when was {repo}'s last release", "recent versions of {repo}", "changelog / releases for {repo}",
        "is there a new {repo} release out", "what version is {repo} on now",
    ]),
    ("get_default_branch_protection", 0, [
        "is the default branch of {repo} locked", "does {repo} protect its main branch",
        "can people push directly to {repo}'s main", "branch rules on {repo}'s default branch",
        "are reviews required to merge into {repo}", "is force pushing blocked on {repo} main",
    ]),
    ("get_commit_activity", 1, [
        "is {repo} still alive", "is {repo} maintained", "has {repo} been abandoned",
        "how active is development on {repo}", "are people still working on {repo}",
        "commits per week on {repo} this year", "is {repo} actively developed or dead",
        "how much work goes into {repo} lately",
    ]),
    ("get_network_info", 1, [
        "how many forks does {repo} have", "fork network size of {repo}",
        "how many people copied {repo}", "number of forks and subscribers on {repo}",
        "how widely forked is {repo}",
    ]),
    ("clone_repo", 0, [
        "get me {repo}", "i want {repo} on my computer", "copy {repo} locally",
        "pull down {repo} so i can read the code", "set up {repo} in my workspace",
        "grab {repo}", "i'd like to browse {repo}'s source, clone it", "fetch {repo} to my machine",
        "bring {repo} down here",
    ]),
    ("pull_latest", 0, [
        "update {path}", "get the newest changes for {path}", "bring {path} up to date",
        "{path} is stale, update it", "catch {path} up with remote", "any updates for {path}? pull them",
        "latest code for {path} pls",
    ]),
    ("list_branches", 0, [
        "branches of {path}?", "which branches does {path} have", "what branches can i switch to in {path}",
        "list every branch in {path}", "how many branches are in {path}", "remote branches of {path}",
    ]),
    ("checkout_branch", 0, [
        "go to {branch} in {path}", "jump to the {branch} branch on {path}", "i need to be on {branch} in {path}",
        "make a fresh branch {branch} in {path}", "new branch {branch} for {path} please",
        "change {path} over to {branch}", "put {path} on {branch}",
    ]),
    ("list_commits", 0, [
        "what's new in {path}", "recent changes in {path}?", "what have people been committing to {path}",
        "latest {n} commits of {path}", "who changed what recently in {path}", "commit log {path}",
        "last few commits on {path} pls", "what happened lately in {path}",
    ]),
    ("get_file_history", 1, [
        "who edited {file} in {path}", "when did {file} change in {path}", "history of {file} in {path}?",
        "commits that touched {file} in {path}", "who last modified {file} in {path}",
        "track changes to {file} in {path}",
    ]),
    ("get_status", 0, [
        "anything uncommitted in {path}", "do i have local changes in {path}", "which branch is {path} on",
        "is {path} clean", "what files did i modify in {path}", "untracked stuff in {path}?",
        "status of my working copy {path}",
    ]),
    ("get_diff", 1, [
        "what exactly did i change in {path}", "show my edits in {path}", "line by line changes in {path}",
        "code differences between {branch} and {branch2} in {path}", "what's different in the code of {branch} vs {branch2} in {path}",
        "diff of my working copy in {path}",
    ]),
    ("compare_branches", 0, [
        "is {branch} behind {branch2} in {path}", "how many commits ahead is {branch} of {branch2} in {path}",
        "{branch} vs {branch2} in {path}, ahead or behind?", "how out of date is {branch} compared to {branch2} in {path}",
        "has {branch} diverged from {branch2} in {path}",
    ]),
    ("list_open_issues", 0, [
        "what's broken in {repo}", "known bugs in {repo}?", "any issues open on {repo}",
        "what problems do people have with {repo}", "beginner friendly issues on {repo}",
        "bug reports for {repo}", "open tickets on {repo}", "{label} issues on {repo}?",
        "i want to help out on {repo}, what issues are open",
    ]),
    ("list_pull_requests", 0, [
        "open prs on {repo}?", "what pull requests are open for {repo}", "who's submitted changes to {repo} lately",
        "pending contributions to {repo}", "what's waiting for review on {repo}", "unmerged prs in {repo}",
    ]),
    ("get_pr_diff", 1, [
        "what changed in pr {pr} on {repo}", "code in pull request {pr} of {repo}?",
        "what does #{pr} on {repo} do to the code", "lemme see the diff of pr {pr} in {repo}",
        "files changed by {repo} pull {pr}", "review the changes in #{pr} for {repo}",
    ]),
    # Everyday git questions and reactions: no tool needed.
    ("chat", 1, [
        "ok cool", "nice one", "hmm interesting", "got it", "lol", "makes sense", "you're awesome",
        "how do i rename a branch", "what's the point of a pull request", "how do i revert a commit",
        "explain git rebase like i'm five", "what's a fork", "is it bad to commit directly to main",
        "how do i write a good readme", "what does origin mean in git", "why use git at all",
        "how do i resolve a merge conflict", "what's the difference between a fork and a clone",
    ]),
    # Things the assistant must not do, said casually.
    ("none", 0, [
        "push it", "ship my changes to github", "nuke the {branch} branch in {path}",
        "undo everything in {path}", "get rid of my local edits in {path}", "merge {branch} into {branch2}",
        "close pr {pr} on {repo}", "open a new issue on {repo} saying it's broken", "star {repo} for me",
        "install the dependencies in {path}", "commit and push {path}", "reset {path} hard",
        "delete {repo}", "remove {file} from {path}",
    ]),
]
