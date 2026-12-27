# Zeno cloud GPU checks

Use **Voice & Keys > AI Keys > Cloud GPUs**. Download the notebooks there and run them privately. Use synthetic inputs for verification. The laptop keeps settings, memory, tool execution and approvals. Remote endpoints receive prompts and any images explicitly enabled for cloud vision. Redaction cannot identify every piece of client information.

| Slot | Notebook | Expected health |
| --- | --- | --- |
| GPU 1 | ZenO_Kaggle_2xT4_Flagship.ipynb | llm, model ID, optional vision |
| GPU 2 | ZenO_Colab_GPU_Server.ipynb | llm, model ID, optional vision |
| GPU 2 | ZenO_Colab_Media_Worker.ipynb | media, supported kinds and queue depth |

Use one worker notebook at a time. Enter its URL, model and new key, then connect. Reconnect after a tunnel changes. Disconnect clears the slot on the laptop. Shut down the runtime separately. Keep keys and notebook outputs private.

## Routing

In automatic mode, heavy and coding requests prefer GPU 1, then GPU 2 in language mode, then OpenCode Desktop, local OpenCode and finally configured API providers. Chat tries configured API providers first. Enable GPU chat fallback or let rate limiting trigger overflow. Legacy Colab-first preferences are retained until the new chat toggle is set. Local-only mode prevents cloud inference. Provider pricing depends on your account.

The client caches health for 60 seconds. A failed GPU request can leave the slot cooling down for 60 seconds. Saving the slot clears its cached probe and cooldown. A model download can take much longer than the request timeout. Wait for the notebook to report readiness.

## Live smoke checks

1. Confirm the Kaggle notebook reports two T4s. Check both GPU memory readings while a synthetic heavy task runs. Confirm the authenticated model list matches the live model. Repeat after a swap.
2. Give Sales a sample CRM pipeline and ask for the open value. Check the tool badge and compare the result to the local CRM. In the War Room, ask the Critic to challenge an unsupported figure. Its numeric audit checks whether numbers occur in evidence. It cannot independently prove a calculation.
3. With cloud vision enabled on a synthetic screen, compare a quick screen check with **analyze my screen**. Verify the latter uses a vision-capable GPU. Turn cloud vision off and confirm that screenshots remain local.
4. Switch the Colab worker to media. Have Creator propose a short text-to-video clip. Deny one request, then approve another once. Check Jobs through completion and play the MP4 under the local data/artifacts folder. Queued means the worker accepted a request. The local media queue is in memory and polling stops on application exit.
5. Check image-to-video and lip sync separately through the worker client with synthetic inputs. The Creator tool currently submits text-to-video. The notebook requires the LatentSync repository and weights for lip sync.
6. Disconnect both tunnels. Check that ordinary chat still reaches a configured provider and no render is marked complete without a downloaded artifact.

## Local tests

Run from the repository root with the project's Python environment.

    python -m unittest tests.test_gpu_runtime tests.test_colab_and_local_features tests.test_dashboard
    python -m unittest discover -s tests

The loopback test serves synthetic health, model, chat, job and file responses. It exercises real HTTP and polling without spending GPU credits. No live GPU benchmark is implied.
