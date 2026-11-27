"""CPU-only TinyLlama inference with the existing LoRA v2 adapter."""

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer


class LLMGenerator:
    def __init__(self, base_model_name, adapter_path, seed=42):
        torch.manual_seed(int(seed))
        self.tokenizer = AutoTokenizer.from_pretrained(
            adapter_path,
            local_files_only=True,
        )
        if self.tokenizer.pad_token is None:
            self.tokenizer.pad_token = self.tokenizer.eos_token

        print("Loading TinyLlama base model on CPU...")
        base_model = AutoModelForCausalLM.from_pretrained(
            base_model_name,
            # FP16 is a transient loading format that keeps the 4 GB
            # container viable; inference modules are normalized below.
            torch_dtype=torch.float16,
            low_cpu_mem_usage=True,
            device_map="cpu",
        )

        print("Loading the existing LoRA v2 adapter...")
        peft_model = PeftModel.from_pretrained(
            base_model,
            adapter_path,
            device_map="cpu",
            is_trainable=False,
        )
        merged_model = peft_model.merge_and_unload()

        print("Applying CPU dynamic qint8 quantization...")
        self.model = torch.quantization.quantize_dynamic(
            merged_model,
            {torch.nn.Linear},
            dtype=torch.qint8,
            inplace=True,
        )
        # Dynamic Linear modules retain qint8 packed weights; all remaining
        # CPU modules and activations use float32 as expected by the kernels.
        self.model.float()
        self.model.config.torch_dtype = torch.float32
        self.model.eval()
        print("TinyLlama reporter ready on CPU.")

    def generate(
        self,
        system_prompt,
        user_prompt,
        max_new_tokens=400,
        temperature=0.3,
        top_p=0.9,
    ):
        chat = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        rendered_prompt = self.tokenizer.apply_chat_template(
            chat,
            tokenize=False,
            add_generation_prompt=True,
        )
        inputs = self.tokenizer(
            rendered_prompt,
            return_tensors="pt",
            truncation=True,
            max_length=1500,
        )
        input_length = inputs["input_ids"].shape[1]
        with torch.inference_mode():
            generated = self.model.generate(
                **inputs,
                max_new_tokens=int(max_new_tokens),
                temperature=float(temperature),
                top_p=float(top_p),
                do_sample=True,
                repetition_penalty=1.3,
                no_repeat_ngram_size=4,
                pad_token_id=self.tokenizer.pad_token_id,
                eos_token_id=self.tokenizer.eos_token_id,
            )
        response_ids = generated[0, input_length:]
        response = self.tokenizer.decode(
            response_ids,
            skip_special_tokens=True,
        ).strip()
        if not response:
            raise RuntimeError("TinyLlama returned an empty response")
        return response
