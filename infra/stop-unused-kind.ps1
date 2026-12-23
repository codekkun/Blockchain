# Run before FedChain setup when neither Kind cluster is needed.
$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$true
$running=docker ps --format '{{.Names}}'
foreach($cluster in 'mini-ax-full-check','kind'){
    $name="$cluster-control-plane"
    if($running -ccontains $name){
        $obj=(docker inspect $name | ConvertFrom-Json)[0]
        if($obj.Config.Labels.'io.x-k8s.kind.cluster' -cne $cluster -or $obj.Config.Labels.'io.x-k8s.kind.role' -cne 'control-plane'){throw "unexpected labels on $name"}
        docker stop $obj.Id
    }
}
