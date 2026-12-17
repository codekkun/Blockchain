import asyncio
async def copy(r,w):
    try:
        while data:=await r.read(65536):
            w.write(data)
            await w.drain()
    finally:
        w.close()
async def bridge(r,w):
    port=w.get_extra_info('sockname')[1]
    try:
        r2,w2=await asyncio.open_connection(targets[port],port)
        await asyncio.gather(copy(r,w2),copy(r2,w))
    finally:
        w.close()
targets={7054:'ca_org1',8054:'ca_org2',9054:'ca_orderer',7050:'orderer.example.com',7051:'peer0.org1.example.com',9051:'peer0.org2.example.com'}
async def main():
    servers=[await asyncio.start_server(bridge,'127.0.0.1',p) for p in targets]
    await asyncio.Event().wait()
asyncio.run(main())
