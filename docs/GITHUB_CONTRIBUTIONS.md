# GitHub identity, attribution and contribution-graph eligibility

Checked 2026-11-06 by the AI session that made the commits, through the GitHub REST API as the
authenticated account. Nothing here changes a setting, a branch or the history; the decisions at
the end belong to the repository owner.

## 1. What was verified

| Item | Finding | How |
|---|---|---|
| Authenticated account | `ayaan-kk` (id 164173557) | `gh api user`. `gh auth status` calls the environment's token "invalid" because a proxy injects the credentials; every API call nevertheless runs as `ayaan-kk`. No credential was printed or requested. |
| Repository | `ayaan-kk/SIT-2` (renamed from `sit-2`; the old URL redirects), **private**, **not a fork** | `gh api repos/ayaan-kk/SIT-2` |
| Default branch | `claude/sit-interference-tomography-aXymH`, at the same commit as `main` (`b7eefe3`) | branches API |
| Pull request | #11, `v2/audit` into `main`, open, not merged, 118 commits at the time of the check | pulls API |
| Commit identity | All 118 commits: author and committer "Ayaan Khan" with the account's GitHub-provided address `164173557+ayaan-kk@users.noreply.github.com`; GitHub links every one of them to `ayaan-kk` as author and as committer | pulls/11/commits, both pages; `git log` |
| Disclosure of AI work | Every commit made in these sessions carries the trailers `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and a link to the session | `git log --format=%B` |
| Signatures | Unsigned (no "Verified" badge). Signing needs the owner's own GPG or SSH key, which this environment does not have and must not imitate | commit verification field |

## 2. GitHub's rules, as documented

From GitHub's article on missing contributions
([docs.github.com](https://docs.github.com/en/account-and-profile/setting-up-and-managing-your-github-profile/managing-contribution-settings-on-your-profile/why-are-my-contributions-not-showing-up-on-my-profile)):
"Commits must be made with an email address that is connected to your account on GitHub" (the
GitHub-provided noreply address counts); "Commits are only counted if they are made in the default
branch or the `gh-pages` branch"; "Commits made in a fork will not count toward your
contributions"; and "you may need to wait for up to 24 hours". For private repositories, the
profile setting decides what others see: with it on, visitors "see the number of private
contributions you made on any given day", without details; with it off, "visitors will only see
your public contributions"
([docs.github.com](https://docs.github.com/en/enterprise-server@3.13/account-and-profile/setting-up-and-managing-your-github-profile/managing-contribution-settings-on-your-profile/showing-your-private-contributions-and-achievements-on-your-profile)).
The article does not say how co-authored or squash-merged commits are counted; nothing here
relies on either.

## 3. What follows for this repository

- The email and fork conditions are met.
- **The branch condition is not.** The commits are on `v2/audit`. Merging PR #11 puts them on
  `main`, and `main` is not the default branch, so after the merge they would still not count
  unless the default branch is `main` (or the pull request targets the default branch).
- Because the repository is private, other people see at most a daily count, and only if the
  owner's "Private contributions" setting is on.

## 4. The owner's decisions (none taken by the AI session)

1. **Review and merge PR #11**, if and when the authors are satisfied. A merge commit (rather than
   squash) keeps each commit with its author, date and disclosure trailers.
2. **Choose the default branch on its merits.** The current default is an automatically named
   working branch; `main` is the project's main line. Making `main` the default is ordinary
   repository hygiene; it should not be done only to colour the contribution graph.
3. **Decide whether to show private contributions** (Profile, "Contribution settings", "Private
   contributions").

What was not done and will not be: backdating, rewriting history, changing the default branch or
any account setting, merging, or creating commits to raise a count. The graph would count commits
that an AI system wrote under the owner's account; the trailers and
`docs/CONTRIBUTION_RECORD.md` say who did what, and the graph should not be presented as a
measure of personal authorship.
