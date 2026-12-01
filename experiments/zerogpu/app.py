# Import spaces before torch or any CUDA-related libraries.
import spaces
import gradio as gr
from probe_models import load_models, run_probe

MODELS = load_models("cuda")

@spaces.GPU(duration=60)
def check_models():
    return run_probe(MODELS, "cuda")

with gr.Blocks() as demo:
    gr.Markdown("# DrumScribeStudio — teste técnico ZeroGPU\nTeste de 12 segundos com áudio artificial. Não recebe dados de usuários.")
    button = gr.Button("Testar os três modelos")
    report = gr.JSON(label="Relatório")
    button.click(check_models, inputs=[], outputs=report, api_name="check_models", concurrency_limit=1)
demo.queue(max_size=2).launch()
