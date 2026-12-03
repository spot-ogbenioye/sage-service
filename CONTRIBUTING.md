# Contributing to Airweave

Thank you for your interest in contributing to Airweave! This document provides guidelines and instructions for contributing to the project.

## Getting Started

### Prerequisites

- [Docker](https://docs.docker.com/get-docker/) and [Docker Compose](https://docs.docker.com/compose/install/)
- Python 3.13 (for backend development)
- Node.js 20+ (for frontend development)
- [Claude Code](https://claude.com/claude-code) (recommended; the repo ships project rules and skills in `.claude/`)

### Open Source Development Workflow

As this is an open source project, we follow the fork and pull request workflow:

1. Fork the repository on GitHub
2. Clone your fork locally
   ```bash
   git clone https://github.com/YOUR-USERNAME/airweave.git
   cd airweave
   ```

3. Add the original repository as upstream
   ```bash
   git remote add upstream https://github.com/airweave-ai/airweave.git
   ```

4. Create a new branch for your changes
   ```bash
   git checkout -b feature/your-feature-name
   ```

5. Make your changes and commit them
6. Push to your fork
   ```bash
   git push origin feature/your-feature-name
   ```

7. Open a pull request from your fork to the main repository

### Setup Development Environment

1. Setup pre-commit hooks
   ```bash
   pip install pre-commit
   pre-commit install
   ```

2. Initial setup with Docker
   ```bash
   ./start.sh
   ```

3. For ongoing development, we recommend using VS Code with our provided launch configurations:
   - Open the project in VS Code
   - Use the "Run and Debug" view (Ctrl+Shift+D or Cmd+Shift+D)
   - Select "FastAPI" configuration to run the backend
   - Select "Debug React" for frontend development
   - Use the "Full Dev Stack" compound launch for full stack development (Docker infrastructure, frontend, API and Temporal worker)

   This is the recommended setup for development: Docker runs only the infrastructure (`docker/docker-compose.dev.yml`), while the API and worker run locally with breakpoints and hot reload. It is more efficient than repeatedly using `./start.sh`.
   See [docs/LOCAL_DEVELOPMENT.md](docs/LOCAL_DEVELOPMENT.md) for the full setup, including IntelliJ/PyCharm, and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for a guide to the codebase.

## Development Workflow

### Code Structure

Airweave is a monorepo with:
- `backend/`: Python FastAPI application
- `frontend/`: React/TypeScript application

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for a full guide to the codebase.

### Coding Standards

- **Backend**: We use [Ruff](https://github.com/astral-sh/ruff) for linting and formatting Python code
- **Frontend**: We use [ESLint](https://eslint.org/) and follow TypeScript best practices
- Pre-commit hooks will automatically check your code before committing

## Adding a Source Integration

Adding a new source integration is straightforward with Claude Code. The repo includes skills that encode the full connector workflow, so Claude can do most of the work.

### Using Claude Code for Source Integration

1. **Read the documentation**
   - Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), section "Source connectors"
   - Examine an existing source such as Slack (`backend/airweave/platform/sources/slack.py` and `backend/airweave/platform/entities/slack.py`)

2. **Give Claude the API reference**
   - Paste the API reference URL into your prompt, or
   - Add the OpenAPI spec to the repo (for example under `backend/airweave/platform/sources/`) and reference its path.

3. **Ask Claude to build the connector with the connector skill**
   - The `/airweave-connector-e2e` skill covers the whole workflow: entity schemas, source implementation, auth configuration and Monke E2E tests.
   - The `/airweave-source-connector` and `/airweave-monke-tests` skills go deeper on each part.

   Example: `/airweave-connector-e2e Build a source connector for Microsoft Teams using the API reference at <url>`

4. **Review the generated code**
   - Check the entity schemas, the source implementation and the auth config in `backend/airweave/platform/auth/yaml/`.

5. **Test your integration**
   - Run the stack ([docs/LOCAL_DEVELOPMENT.md](docs/LOCAL_DEVELOPMENT.md)), add a source connection for your connector and run a sync (see "Verifying it works").
   - Run its Monke tests (see the `/airweave-monke-tests` skill).

### Source Integration Structure

A complete source integration consists of:

1. **Entity Schemas** (`backend/airweave/platform/entities/your_service.py`)
   - Define the data structures for each entity type
   - Extend from base classes like `BaseEntity`, `ChunkEntity`, or `FileEntity`

2. **Source Connector** (`backend/airweave/platform/sources/your_service.py`)
   - Implement authentication and API communication
   - Create entity generators for each resource type
   - Handle pagination, error retries, and file processing if needed

### Pull Request Process

1. Ensure your fork is up to date with the upstream repository
   ```bash
   git fetch upstream
   git merge upstream/main
   ```

2. Make your changes
3. Ensure all tests pass and linting checks pass
4. Submit a pull request to the main repository
5. Update the PR description with any relevant information
6. Respond to any feedback from maintainers

### Commit Messages

Follow conventional commit format for clear, consistent history:
```
type(scope): short summary

Optional longer description
```

Types: `feat`, `fix`, `docs`, `style`, `refactor`, `test`, `chore`

Example: `feat(sources): add support for Notion API`

## Testing

- **Backend**: Run `pytest` in the backend directory
- **Frontend**: Run `npm test` in the frontend directory
- Use the "Pytest Debug" launch configuration in VS Code for debugging tests

## Documentation

- Update documentation when changing functionality
- Document new features, APIs, and configuration options

## Need Help?

If you have any questions or need assistance, please:
- Open an issue for discussion
- Contact us directly!

Thank you for contributing to Airweave!
