# Sentio plugins for Hermes

Review Word documents in Sentio One or give your Hermes agents a set of coding skills. This repository contains **Sentio Document Editor** and **21 ECC packs**. Each installs independently.

| I want to… | Start here |
| --- | --- |
| Review a Word document with an agent | [Set up Sentio Document Editor](plugins/sentio-document-editor/README.md) |
| Add coding skills to a Hermes profile | [Install ECC packs](#install-ecc-packs) |
| Pick skills for a specific project | [Browse the packs](#browse-the-packs) |
| Develop or test a plugin | [Development](#development) |

## Sentio Document Editor

Select the paragraphs and references you want reviewed, then preview what the agent will receive. The agent returns proposed edits. You decide which changes to apply and where to save the copy.

If your Sentio One build lists **Marketplace → Plugins → Sentio Document Editor**, select the agent and machine first, then choose **Install**. For a remote agent, the plugin runs on the remote gateway. The [editor guide](plugins/sentio-document-editor/README.md) covers Git installation, a first review, privacy, and troubleshooting.

## Install ECC packs

You'll need Git and Python 3.10 or later. Run these commands on the machine that hosts the agent.

```sh
git clone https://github.com/TheophilusChinomona/awesome-sentio-plugins.git
cd awesome-sentio-plugins
```

**Back up any customized packs first.** The installer removes each selected pack's existing directory before copying the new one. The default destination is `~/.hermes/plugins`. For a different profile, choose that profile's plugins directory.

To choose packs interactively, run `python installer.py`. Enter comma-separated numbers and confirm the destination. For a Python project, you can install a starter set directly.

```sh
python installer.py --plugins ecc-core,ecc-python --target ~/.hermes/plugins
```

Restart the gateway and run `hermes plugins list` in the same profile. Check that the selected packs appear and enable the ones you want to use. The `--plugins all` option copies every `ecc-*` directory, including the router. It leaves Sentio Document Editor untouched.

## Browse the packs

| Area | Packs |
| --- | --- |
| Planning and quality | [Core](plugins/ecc-core) · [Architecture](plugins/ecc-architecture) · [Code review](plugins/ecc-code-review) · [Testing](plugins/ecc-testing) |
| Operations and documentation | [DevOps](plugins/ecc-devops) · [Security](plugins/ecc-security) · [Documentation](plugins/ecc-documentation) |
| Languages and frameworks | [C++](plugins/ecc-cpp) · [Dart and Flutter](plugins/ecc-dart-flutter) · [.NET](plugins/ecc-dotnet) · [Go](plugins/ecc-go) · [Java and Kotlin](plugins/ecc-java-kotlin) · [Perl](plugins/ecc-perl) · [PHP](plugins/ecc-php) · [Python](plugins/ecc-python) · [Rust](plugins/ecc-rust) · [Swift](plugins/ecc-swift) · [TypeScript](plugins/ecc-typescript) |
| Specialized skills | [Machine learning and AI](plugins/ecc-ml-ai) · [Extras](plugins/ecc-extras) |
| Skill selection | [Auto-router](plugins/ecc-auto-router) suggests relevant skills before a model call. |

## Development

Run these checks from a checkout that includes the editor. The repository tests cover the installer and pack structure. The second suite exercises document permissions, review requests, and packaging with a simulated model.

```sh
python -m pip install pytest ruff bandit
python -m pytest -q
python -m unittest discover -s plugins/sentio-document-editor/tests
python -m ruff check .
python -m bandit -q -r installer.py plugins
```

See [Contributing](CONTRIBUTING.md) for the development workflow. When [reporting a problem](https://github.com/TheophilusChinomona/awesome-sentio-plugins/issues), include the plugin version, Hermes version, operating system, and whether the gateway is local or remote. Use a small synthetic example and remove credentials, file paths, and private document text.
