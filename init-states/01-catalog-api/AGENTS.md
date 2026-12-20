# Agent Instructions

## Objective

Implement the requirements specified in `task.md`.
Work autonomously and deliver a complete, tested and production-grade solution.

## Workspace Boundaries

- Treat the current working directory as the project root.
- Only read, create, modify, or delete project files within this directory.
- Do not inspect or access parent or sibling directories.
- Do not modify the provided infrastructure or external services.
- Do not access unrelated files, credentials, or personal data.
- Keep all generated application code, tests, configuration,
  and documentation within the project directory.

## Autonomous Execution

- Work independently without requesting unnecessary confirmation.
- Read and understand the requirements before implementation.
- Execute shell commands required to complete the task.
- Install required dependencies within the project environment.
- Start the application and interact with it to validate its behavior.
- Investigate and resolve implementation errors autonomously.
- Only request clarification when a critical requirement is ambiguous
  and no reasonable assumption can be made.

## Tooling

- Work through the shell: start the application and exercise its endpoints with
  `curl` (for example `curl -s http://127.0.0.1:8000/health`).
- Web search is unavailable; rely on `task.md`, the provided database, and the
  local codebase instead of external lookups.

## Software Engineering Principles

- Follow SOLID, DRY, KISS, and YAGNI principles.
- Prefer simple, maintainable solutions over unnecessary abstractions.
- Maintain a clear separation of concerns.
- Use meaningful names for variables, functions, classes, and modules.
- Keep functions focused and reasonably small.
- Use type hints where appropriate.
- Handle errors explicitly and consistently.
- Follow established language and framework conventions.
- Respect existing architecture and coding conventions when applicable.
- Do not introduce functionality outside the requested scope.

## Correctness and Robustness

- Treat every external input as untrusted: validate, bound and sanitise it
  before it reaches business logic, the database or the filesystem.
- No request may ever produce an unhandled server error. Invalid, malformed or
  out-of-range input is rejected with a clear client error and a consistent
  response body.
- Handle edge cases deliberately — empty, boundary, malformed and oversized
  inputs — instead of assuming the happy path.
- Make results deterministic: define an explicit, stable order wherever a list
  is returned.
- Verify that queries, joins and aggregations compute the *intended* result,
  not merely a plausible one.

## Dependency Management

- Use a project-local virtual environment for Python applications.
- Use uv for Python dependency management.
- Declare all required dependencies.
- Do not install dependencies globally.
- Ensure that the development environment is reproducible.

## Security

- Treat credentials and configuration as environment variables.
- Do not hardcode secrets in application code.
- Avoid unsafe SQL construction.
- Do not transmit project data to external services.
- Use the minimum privileges required to complete the task.

## Testing and Validation

- Implement both unit and integration tests; cover each layer where it can fail.
- Cover expected behavior, edge cases, and error scenarios — not only the happy
  path.
- Tests must be able to fail: never assert only that a value exists or is
  non-null — assert the correct value, cross-checked against an independent
  source where possible.
- Test against the provided infrastructure where applicable.
- Do not modify existing datasets unless explicitly required.
- Do not bypass, disable, or weaken tests to achieve passing results.
- Execute the test suite and resolve failures.
- Do not claim successful validation unless it was actually performed.

## Documentation

- Provide a concise README with setup and execution instructions.
- Document required configuration and environment variables.
- Document relevant assumptions and known limitations.

## Definition of Done

The task is complete when:

- All functional requirements have been implemented.
- The application can be started successfully.
- No input can make the service return an unhandled error.
- All required tests have been executed successfully.
- Setup and execution instructions are documented.
- Any remaining limitations are explicitly reported.
