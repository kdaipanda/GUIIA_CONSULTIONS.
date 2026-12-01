import os
from dotenv import load_dotenv

load_dotenv()

api_key = os.getenv('ANTHROPIC_API_KEY', '')
model = os.getenv('ANTHROPIC_MODEL', 'claude-sonnet-5-5')
deprecated = {
    'claude-sonnet-4-6': 'claude-sonnet-5-5',
    'claude-sonnet-4-5': 'claude-sonnet-5-5',
    'claude-sonnet-4-5-20250929': 'claude-sonnet-5-5',
    'claude-sonnet-4-20250514': 'claude-sonnet-5-5',
    'claude-3-5-sonnet-20241022': 'claude-sonnet-5-5',
}
if model in deprecated:
    print(f"  (obsoleto: {model} -> {deprecated[model]})")
    model = deprecated[model]

print('=== Configuracion de Claude (Anthropic) ===')
print(f'API Key (ANTHROPIC_API_KEY): {"SI" if api_key else "NO"} configurada')
if api_key:
    print(f'  Longitud: {len(api_key)} caracteres')
    print(f'  Prefijo: {api_key[:10]}...' if len(api_key) > 10 else '')

print(f'Modelo (ANTHROPIC_MODEL): {model}')

# Verificar si el SDK está disponible
try:
    from anthropic import Anthropic
    print('SDK de Anthropic: Disponible')

    if api_key:
        print('\nProbando conexion...')
        try:
            client = Anthropic(api_key=api_key)
            create_kwargs = {
                "model": model,
                "max_tokens": 50,
                "messages": [{
                    "role": "user",
                    "content": "Responde solo con 'OK' si puedes leer esto."
                }],
            }
            if "sonnet-5" in model or "opus-5" in model:
                create_kwargs["output_config"] = {"effort": "low"}
            message = client.messages.create(**create_kwargs)
            response_text = message.content[0].text if message.content else "Sin respuesta"
            print(f'Respuesta: {response_text[:100]}')
            print('Estado: Conexion exitosa!')
        except Exception as e:
            print(f'Estado: Error al conectar')
            print(f'Error: {str(e)[:300]}')
    else:
        print('No se puede probar conexion: falta la API key')

except ImportError:
    print('SDK de Anthropic: NO disponible')
    print('Instala con: pip install anthropic')
