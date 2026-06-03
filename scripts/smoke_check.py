import urllib.request, json
print(urllib.request.urlopen('http://localhost:8000/api/v1/health').read().decode())
