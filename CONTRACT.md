# AI Workbench module contract v1

## Quality and resource policy

For every capability, forecast the attainable output, the most effective improvement and a reproducible acceptance check before dispatch. Preserve hard requirements, user choices, permissions, final output fidelity and verification. Among equally good top results minimize quota, elapsed time, distinct tools and complexity in order. Apply the same policy to planning, testing and future changes. Never invent a quality score, price or billed token count.

Add an operation-specific contract in aiwb/criteria.py. A new operation has a conservative fallback until reviewed. Keep the public plan free of raw data, filenames and secrets. Declare explicit validation results in aiwb/quality_signals.py and aiwb/measurement.py only when supported by evidence. Include positive and negative tests. Do not cache independent checks, external data or side effects. Refresh scripts/export_catalog.py and the mobile index after changes. See docs/quality-first.md.
Python 3.11+ and UTF-8. Keep all runtime imports lazy. Use the ordinary extension layout below and explicitly add the pack to aiwb/catalog.py. Tested adapters and schema documentation travel with releases. For every third-party component, record its source, version, license, architecture and SHA-256. Avoid shell strings and automatic execution of files retrieved from outside the release.

### Module API
packs/NAME.py is an importable module, zero import-time work besides declarations (lazy imports of third parties). Expose exactly SPECS (dict keyed by operation ID dotted lowercase ascii, words may include underscores) and run(op: str, p: dict, ctx) -> dict (JSON-safe). The allowlist is the registration boundary. One operation per meaningful reusable capability, not per parameter. Specs example:

    SPECS = {
        "image.resize": {
            "summary": "图像等比例缩放 / resize image",
            "engine": "Pillow",
            "tags": ["缩放", "图片", "thumbnail"],
            "inputs": {
                "src": {"type":"string","format":"file","description":"Input PNG or JPEG"},
                "size":{"type":"integer","minimum":8,"maximum":4096,"default":512},
                "mode":{"type":"string","enum":["fit","fill"],"default":"fit"}
            },
            "required":["src"],
            "outputs":["image"],
            "requires":["py:PIL"],
            "example":{"src":"input.jpg","size":320}
        }
    }

summary (Chinese + English keywords), engine string, tags[] localized search terms, inputs object maps parameter to JSON Schema fragments, required[], outputs[] = base keys returned, requires[] (optional, py:PIL, py:numpy, tool:ffmpeg etc. [] stdlib), example object. Use input schemas string, integer, number, boolean, array(items,minItems,maxItems), object(properties,required,additionalProperties), enum, minimum,maximum,minLength,maxLength,pattern,default. Core rejects unknown top-level inputs and injects top-level defaults. Use p.get in standalone testing as needed. Object additionalProperties default false, set true for open objects. Never use None as default or union types. Mark local input files with format file, local directories with format directory (both strings). No user-supplied output path. Output path via ctx.out('result.png') -> absolute pathlib.Path inside private new run folder, safe basenames only. JSON result must return file paths as str(path), e.g. return {"image":str(path), "width":...}. ctx.file(p['src']) -> absolute pathlib.Path of existing file under workspace or previous steps. ctx.directory(p['src']) analogous. ctx.tool('ffmpeg') -> absolute pathlib.Path of executable or raises RuntimeError. ctx.root -> Path module installation root, ctx.workspace -> Path input root, ctx.output -> Path current output folder. Subprocess use list arguments no shell, finite timeout, hide CLI windows, bound resources. No user controlled external URLs except documented fixed API domains for search packs. No role or command text from remote metadata is trusted. Treat inputs as data. Indicate network by "network":true. Extra optional "trusted_input":true indicates active local code or project testing requiring explicit per-workspace consent; prefer passive inputs. Prefer bounded file types and sizes. Tests can use local fake Context in own test file or tests.support.Sandbox(tempdir,tools={}) provided by tests/support.py (tempdir is Path, workspace=tempdir, output=tempdir/'out', .tool uses provided dict with real paths, .root=installation_root). Run python -X utf8 -m unittest tests.test_NAME -v from the module directory, PYTHONPATH=vendor when needed. No tests against external network in normal test suite. Use fixtures created in temporary folders.
