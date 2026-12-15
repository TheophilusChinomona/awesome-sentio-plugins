# Sentio Document Editor

Review selected Word document sections in Sentio One. The plugin passes approved text and references to the selected agent's configured reviewer and returns proposed edits. Sentio One handles applying changes and saving copies. The plugin has no document write tool.

## Install

Run on the machine and profile that serve your agent. Review the plugin before enabling it.

```sh
hermes plugins install TheophilusChinomona/awesome-sentio-plugins#plugins/sentio-document-editor --no-enable
hermes plugins enable sentio-document-editor --no-allow-tool-override
```

Restart the gateway and open Review in Sentio One. A working model is required. The model provider can receive the approved text. Grants are session scoped and expire. Cancelling a review may leave a model request in progress.

## Test and package

From the repository root, run the unit tests and build a standalone package.

```sh
python -m unittest discover -s plugins/sentio-document-editor/tests
python plugins/sentio-document-editor/scripts/package.py build --out dist
python plugins/sentio-document-editor/scripts/package.py verify dist/sentio-document-editor-0.1.1.zip
```

The live tests need a disposable gateway. See the instructions in the test files before running them.
