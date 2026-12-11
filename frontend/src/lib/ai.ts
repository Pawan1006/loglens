// Small helpers about the AI model used for the optional paragraph.

/** True if the model is a Llama model. The Llama license asks us to say "Built with Llama". */
export function isLlamaModel(model: string): boolean {
  return model.toLowerCase().includes('llama')
}