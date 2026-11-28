
> [!WARNING]
> **This is a prototype repo used while porting Higgs Audio v2 to 🤗 transformers. It is not maintained.**
>
> **Official repo: [bosonai/higgs-audio-v2-tokenizer](https://huggingface.co/bosonai/higgs-audio-v2-tokenizer)**, maintained by Boson AI. It has the same weights and config, plus the license, docs and future updates.
>
> Please switch your code to the official repo:
>
> ```diff
> - model_id = "eustlb/higgs-audio-v2-tokenizer"
> + model_id = "bosonai/higgs-audio-v2-tokenizer"
> ```

# Higgs Audio v2 Tokenizer (prototype)

The files here are byte-identical to [bosonai/higgs-audio-v2-tokenizer](https://huggingface.co/bosonai/higgs-audio-v2-tokenizer). This repo stays online so existing code keeps working, but it won't receive updates.

```python
from transformers import AutoFeatureExtractor, HiggsAudioV2TokenizerModel

model_id = "bosonai/higgs-audio-v2-tokenizer"
feature_extractor = AutoFeatureExtractor.from_pretrained(model_id)
model = HiggsAudioV2TokenizerModel.from_pretrained(model_id)
```

Requires `transformers>=5.3.0`. See the [transformers docs](https://huggingface.co/docs/transformers/model_doc/higgs_audio_v2_tokenizer).
