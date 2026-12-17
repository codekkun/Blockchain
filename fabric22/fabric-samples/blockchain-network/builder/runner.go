package main
import ("os";"encoding/json";"syscall";"path/filepath")
func must(err error){if err!=nil{panic(err)}}
func main(){
 d:=os.Args[2]
 b,e:=os.ReadFile(filepath.Join(d,"chaincode.json"));must(e)
 var m map[string]string; must(json.Unmarshal(b,&m))
 os.Setenv("CORE_CHAINCODE_ID_NAME",m["chaincode_id"])
 os.Setenv("CORE_PEER_TLS_ENABLED","true")
 for k,v:=range map[string]string{"client_cert":"CORE_TLS_CLIENT_CERT_FILE","client_key":"CORE_TLS_CLIENT_KEY_FILE","root_cert":"CORE_PEER_TLS_ROOTCERT_FILE"}{
 p:=filepath.Join(d,k);must(os.WriteFile(p,[]byte(m[k]),0600));os.Setenv(v,p)
 }
 f:=filepath.Join(os.Args[1],"fedchain");must(syscall.Exec(f,[]string{f,"-peer.address="+m["peer_address"]},os.Environ()))
}
