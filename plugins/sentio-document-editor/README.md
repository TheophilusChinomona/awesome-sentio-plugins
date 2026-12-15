# Sentio Document Editor

**Hermes plugin · Version 0.1.1 · Sentio One**

Get suggested edits for selected Word paragraphs while keeping control of the document. The plugin sends the approved text to the agent’s configured reviewer and returns proposals. Sentio One applies the changes you accept and saves the copy.

## Install

Choose the machine and profile that run your agent. If you use a remote agent from a laptop, install the plugin on the remote gateway. The reviewer needs a working model there.

### From Sentio One

1. Open **Marketplace → Plugins** and select the agent and machine.
2. Search for **Sentio Document Editor**. Choose **Install**, review the source and permissions, and confirm.
3. Check that the plugin is enabled. If prompted, restart the selected gateway. Return to your document and choose **Check again**.

The desktop bundle includes an archive for offline distribution. The Marketplace Git installer needs network access. If your build only shows manual setup, use the command below.

### From the Hermes CLI

Run this on the gateway host in the intended profile. The command pins the [source revision packaged with Sentio One](https://github.com/TheophilusChinomona/awesome-sentio-plugins/tree/be862ab9553f2e9918464beede22517b95ac597d/plugins/sentio-document-editor), so it also works before the plugin reaches the default branch.

```sh
hermes plugins install "https://github.com/TheophilusChinomona/awesome-sentio-plugins#plugins/sentio-document-editor" --ref be862ab9553f2e9918464beede22517b95ac597d --no-enable --no-deps
hermes plugins enable sentio-document-editor --no-allow-tool-override
hermes plugins list
```

Hermes may identify this as a custom Git source. Check the repository and revision before enabling it. Restart the gateway after enabling the plugin.

### From an offline archive

Locate `sentio-document-editor-0.1.1.zip` under `resources/plugins` in a desktop build that includes the bundle. Transfer it to the gateway host and compare its SHA-256 with the trusted checksum for that build. Extract it into the profile’s plugins directory so the manifest is at `plugins/sentio-document-editor/plugin.yaml`. Stop if that folder already exists to avoid mixing versions. Run the enable and list commands above, then restart the gateway.

## Try a first review

Create a disposable Word document with two paragraphs. Put “Payment is due within 60 days.” in the first and “Delivery is scheduled for June.” in the second.

1. Open **Review with Sentio** and select only the payment paragraph.
2. Ask the reviewer to change the payment period to 30 days.
3. Check the preview. The delivery paragraph should be absent. Confirm the request.
4. Inspect the suggested replacement. Accept or reject it, then save a copy if you want to keep the change.

The reviewer can return no proposals. Changes to tables, images, and tracked changes are outside this review workflow.

## What the agent can access

- The configured model provider can receive your instruction, approved sections, and approved reference text. Check the preview before sending confidential material.
- Access is scoped to the agent, session, document, and revision. The default grant lifetime is 15 minutes. A completed review closes its grant.
- The plugin checks that each proposed quote occurs exactly once in its section and that edits do not overlap. Its tools cannot write the document.
- Cancelling in Sentio One can leave a model call running on the gateway. The reviewer requests a 120-second timeout.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Installed, but Review still says the plugin is missing | Run `hermes plugins list` under the agent’s profile on its gateway. Check the profile and machine selected in Sentio One. |
| Plugin disabled | Enable it, restart the gateway, then choose **Check again**. |
| Reviewer unavailable | Verify the model configuration and provider access for this agent. A successful plugin check alone does not exercise the model. |
| Proposal rejected or document changed | Reopen Review to capture the current revision. Try a smaller selection with a unique passage. |
| Gateway unreachable | Reconnect to the selected machine before retrying. Installing another local copy will not repair a remote connection. |

## Develop and package

Run from the [repository root](../../README.md) with Python 3.10 or later. The tests use synthetic content and a simulated reviewer.

```sh
python -m unittest discover -s plugins/sentio-document-editor/tests
python plugins/sentio-document-editor/scripts/package.py build --out dist
python plugins/sentio-document-editor/scripts/package.py verify dist/sentio-document-editor-0.1.1.zip
```

The build produces a ZIP, a SHA-256 sidecar, and a file manifest. The ZIP includes this README, so documentation changes affect its checksum. Verification checks the archive layout and loads the plugin in an isolated interpreter.

See the [request and response examples](contract/v1), [plugin manifest](plugin.yaml), and [review skill](skills/sentio-document-editor/SKILL.md). The [live gateway test](tests/live_matrix.py) requires a disposable Hermes home and a local test model.
