import {getDocument} from 'unpdf/pdfjs'

self.onmessage=async (event:MessageEvent<ArrayBuffer>)=>{
  try{
    const task=getDocument({data:new Uint8Array(event.data),useSystemFonts:false,useWasm:false,
      disableFontFace:true,useWorkerFetch:false,stopAtErrors:true})
    const pdf=await task.promise
    try{
      if(pdf.numPages>30)throw new Error('page-limit')
      let text=''
      for(let i=1;i<=pdf.numPages;i++){
        const page=await pdf.getPage(i)
        const reader=page.streamTextContent().getReader()
        try{
          for(;;){
            const {value,done}=await reader.read()
            if(done)break
            for(const item of value.items){
              if('str' in item)text+=item.str+(item.hasEOL?'\n':' ')
            }
            if(text.length>262144)throw new Error('text-limit')
          }
          text+='\n'
        }finally{reader.releaseLock();page.cleanup()}
      }
      self.postMessage({text})
    }finally{await task.destroy()}
  }catch(error){
    const reason=error instanceof Error?error.message:''
    self.postMessage({error:reason==='page-limit'||reason==='text-limit'?'Choose a shorter notice (up to 30 pages and 256 KB of text).':'This PDF could not be read. Choose an unlocked PDF with selectable text.'})
  }
}
