# Trailing Whitespace Orb

[![CircleCI](https://dl.circleci.com/status-badge/img/gh/circleci-orbs-mamono210/trailing-whitespace/tree/main.svg?style=svg)](https://dl.circleci.com/status-badge/redirect/gh/circleci-orbs-mamono210/trailing-whitespace/tree/main)
[![CircleCI Orb Version](https://badges.circleci.com/orbs/orbss/trailing-whitespace.svg)](https://circleci.com/developer/orbs/orb/orbss/trailing-whitespace)
[![GitHub License](https://img.shields.io/badge/license-MIT-lightgrey.svg)](LICENSE)

A CircleCI Orb for detecting trailing whitespace in Git-tracked text files.

The check fails when trailing spaces or tabs are found.

## Features

* Checks Git-tracked files only.
* Ignores untracked files.
* Ignores binary files.
* Detects trailing spaces and tabs.
* Supports LF line endings.
* Supports CRLF line endings.
* Fails the CircleCI step when trailing whitespace is detected.
* Propagates errors when the check itself cannot be executed.

## Usage

### Run the command in your own job

Use the `default` executor and run `checkout` before `execute`. This example uses
v1.0.0 and also works with v1.1.0.

```yaml
version: 2.1

orbs:
  trailing-whitespace: orbss/trailing-whitespace@1.0.0

jobs:
  trailing-whitespace:
    executor: trailing-whitespace/default
    steps:
      - checkout
      - trailing-whitespace/execute

workflows:
  check:
    jobs:
      - trailing-whitespace
```

### Call the check job from a workflow (v1.1.0)

The `check` job checks out the repository and runs `execute`. Give it the name
`trailing-whitespace` so that `after-check` can wait for it using `requires`.

```yaml
version: 2.1

orbs:
  trailing-whitespace: orbss/trailing-whitespace@1.1.0

jobs:
  after-check:
    executor: trailing-whitespace/default
    steps:
      - run: echo "Whitespace check passed"

workflows:
  check:
    jobs:
      - trailing-whitespace/check:
          name: trailing-whitespace
      - after-check:
          requires:
            - trailing-whitespace
```

Set `image` or `resource_class` on `trailing-whitespace/check` to override the
defaults of `cimg/python:3.14` and `small`. The supported resource classes are
`small`, `medium`, `medium+`, and `large`.

## Checkout requirement

Choose a custom image that supports CircleCI's `checkout` step and has Git and
Bash on `PATH`. Include an SSH client if your checkout uses SSH.
[CircleCI custom image requirements](https://circleci.com/docs/guides/execute/custom-images/)

The check uses `git grep` to inspect tracked files. Bash expands `\r` inside
`$'[[:blank:]]+\r$'` to a carriage return, so the pattern catches spaces or tabs
immediately before the CR in a CRLF line ending.

## Check behavior

| Condition                           | Result  |
| ----------------------------------- | ------- |
| No trailing whitespace is found     | Success |
| Trailing whitespace is found        | Failure |
| The check itself cannot be executed | Failure |

Trailing whitespace is detected immediately before both LF and CRLF line endings.

The check targets spaces and tabs. The CR character used by CRLF line endings is not treated as trailing whitespace by itself.

## License

This project is licensed under the [MIT License](LICENSE).

